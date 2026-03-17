# Địa Chi: dữ liệu chuẩn hóa cho agent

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
```

## Schema

<!-- merged in YAML below -->
```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
element_fields:
  - code         # mã định danh ASCII không dấu
  - name_vi      # tên tiếng Việt có dấu
  - am_duong     # am | duong
  - ngu_hanh     # moc | hoa | tho | kim | thuy
  - phuong_vi    # dong | nam | tay | bac | dong_bac | tay_nam | dong_nam | tay_bac
  - mua          # xuan | ha | thu | dong
  - thang_duong  # tháng dương lịch tương ứng (số nguyên)
  - gio_canh     # khung giờ Canh (chuỗi)
  - dong_vat     # con vật đại diện

relationship_fields:
  - relation_type  # luc_hop | luc_xung | tam_hop | tam_hinh
  - participants   # danh sách địa chi tham gia (code)
  - result         # kết quả / ngũ hành hội tụ (tam_hop)
  - meaning        # ý nghĩa luận đoán
```

## Elements

| code  | name_vi | am_duong | ngu_hanh | phuong_vi | mua   | thang_duong | gio_canh  | dong_vat |
| ----- | ------- | -------- | -------- | --------- | ----- | ----------- | --------- | -------- |
| ty    | Tý      | duong    | thuy     | bac       | dong  | 12          | 23h–1h    | Chuột    |
| suu   | Sửu     | am       | tho      | dong_bac  | dong  | 1           | 1h–3h     | Trâu     |
| dan   | Dần     | duong    | moc      | dong_bac  | xuan  | 2           | 3h–5h     | Hổ       |
| mao   | Mão     | am       | moc      | dong      | xuan  | 3           | 5h–7h     | Thỏ      |
| thin  | Thìn    | duong    | tho      | dong_nam  | xuan  | 4           | 7h–9h     | Rồng     |
| Tị    | Tị      | am       | hoa      | dong_nam  | ha    | 5           | 9h–11h    | Rắn      |
| ngo   | Ngọ     | duong    | hoa      | nam       | ha    | 6           | 11h–13h   | Ngựa     |
| mui   | Mùi     | am       | tho      | tay_nam   | ha    | 7           | 13h–15h   | Dê       |
| than  | Thân    | duong    | kim      | tay_nam   | thu   | 8           | 15h–17h   | Khỉ      |
| dau   | Dậu     | am       | kim      | tay       | thu   | 9           | 17h–19h   | Gà       |
| tuat  | Tuất    | duong    | tho      | tay_bac   | thu   | 10          | 19h–21h   | Chó      |
| hoi   | Hợi     | am       | thuy     | tay_bac   | dong  | 11          | 21h–23h   | Lợn      |

<!-- merged in YAML below -->
## Elements (YAML for extraction)

```yaml
# TYPE: data | core_elements
# SECTION: dia_chi_data
dia_chi:
  - { code: ty,   name_vi: Tý,   am_duong: duong, ngu_hanh: thuy, phuong_vi: bac,      mua: dong,  thang_duong: 12, gio_canh: "23h–1h",  dong_vat: Chuột }
  - { code: suu,  name_vi: Sửu,  am_duong: am,    ngu_hanh: tho,  phuong_vi: dong_bac,  mua: dong,  thang_duong: 1,  gio_canh: "1h–3h",   dong_vat: Trâu }
  - { code: dan,  name_vi: Dần,  am_duong: duong, ngu_hanh: moc,  phuong_vi: dong_bac,  mua: xuan,  thang_duong: 2,  gio_canh: "3h–5h",   dong_vat: Hổ }
  - { code: mao,  name_vi: Mão,  am_duong: am,    ngu_hanh: moc,  phuong_vi: dong,      mua: xuan,  thang_duong: 3,  gio_canh: "5h–7h",   dong_vat: Thỏ }
  - { code: thin, name_vi: Thìn, am_duong: duong, ngu_hanh: tho,  phuong_vi: dong_nam,  mua: xuan,  thang_duong: 4,  gio_canh: "7h–9h",   dong_vat: Rồng }
  - { code: Tị,   name_vi: Tị,   am_duong: am,    ngu_hanh: hoa,  phuong_vi: dong_nam,  mua: ha,    thang_duong: 5,  gio_canh: "9h–11h",  dong_vat: Rắn }
  - { code: ngo,  name_vi: Ngọ,  am_duong: duong, ngu_hanh: hoa,  phuong_vi: nam,       mua: ha,    thang_duong: 6,  gio_canh: "11h–13h", dong_vat: Ngựa }
  - { code: mui,  name_vi: Mùi,  am_duong: am,    ngu_hanh: tho,  phuong_vi: tay_nam,   mua: ha,    thang_duong: 7,  gio_canh: "13h–15h", dong_vat: Dê }
  - { code: than, name_vi: Thân, am_duong: duong, ngu_hanh: kim,  phuong_vi: tay_nam,   mua: thu,   thang_duong: 8,  gio_canh: "15h–17h", dong_vat: Khỉ }
  - { code: dau,  name_vi: Dậu,  am_duong: am,    ngu_hanh: kim,  phuong_vi: tay,       mua: thu,   thang_duong: 9,  gio_canh: "17h–19h", dong_vat: Gà }
  - { code: tuat, name_vi: Tuất, am_duong: duong, ngu_hanh: tho,  phuong_vi: tay_bac,   mua: thu,   thang_duong: 10, gio_canh: "19h–21h", dong_vat: Chó }
  - { code: hoi,  name_vi: Hợi,  am_duong: am,    ngu_hanh: thuy, phuong_vi: tay_bac,   mua: dong,  thang_duong: 11, gio_canh: "21h–23h", dong_vat: Lợn }
```

## Relationships

### Lục Hợp (6 cặp tương hợp)

*Ý nghĩa: hòa hợp, liên kết, che chở, tụ hội.*

| chi_1 | chi_2 |
| ----- | ----- |
| ty    | suu   |
| dan   | hoi   |
| mao   | tuat  |
| thin  | dau   |
| Tị    | than  |
| ngo   | mui   |

```yaml
# TYPE: data | relationships
# SECTION: luc_hop
luc_hop:
  relation_type: luc_hop
  meaning: hòa hợp, liên kết, che chở
  pairs:
    - [ty, suu]
    - [dan, hoi]
    - [mao, tuat]
    - [thin, dau]
    - [Tị, than]
    - [ngo, mui]
```

### Lục Xung (6 cặp xung khắc)

*Ý nghĩa: đối kháng, tan rã, biến động, kích động hào động.*

| chi_1 | chi_2 |
| ----- | ----- |
| ty    | ngo   |
| suu   | mui   |
| dan   | than  |
| mao   | dau   |
| thin  | tuat  |
| Tị    | hoi   |

```yaml
# TYPE: data | relationships
# SECTION: luc_xung
luc_xung:
  relation_type: luc_xung
  meaning: đối kháng, tan rã, biến động
  pairs:
    - [ty, ngo]
    - [suu, mui]
    - [dan, than]
    - [mao, dau]
    - [thin, tuat]
    - [Tị, hoi]
```

### Tam Hợp (hội tụ thành cục)

*Ý nghĩa: sức mạnh tập thể, hội tụ ngũ hành — làm thay đổi ngũ hành của hào.*

| chi_1 | chi_2 | chi_3 | ket_qua   |
| ----- | ----- | ----- | --------- |
| than  | ty    | thin  | thuy_cuc  |
| Tị    | dau   | suu   | kim_cuc   |
| dan   | ngo   | tuat  | hoa_cuc   |
| hoi   | mao   | mui   | moc_cuc   |

```yaml
# TYPE: data | relationships
# SECTION: tam_hop
tam_hop:
  relation_type: tam_hop
  meaning: hội tụ ngũ hành, làm thay đổi ngũ hành của hào tham gia
  groups:
    - participants: [than, ty, thin]
      result: thuy_cuc
      ngu_hanh: thuy
    - participants: [Tị, dau, suu]
      result: kim_cuc
      ngu_hanh: kim
    - participants: [dan, ngo, tuat]
      result: hoa_cuc
      ngu_hanh: hoa
    - participants: [hoi, mao, mui]
      result: moc_cuc
      ngu_hanh: moc
```

### Tam Hình (quan hệ hình hại)

*Ý nghĩa: tổn thương, rắc rối, hình phạt pháp luật, tai ương.*

| loai_hinh      | participants            | ghi_chu                              |
| -------------- | ----------------------- | ------------------------------------ |
| vo_on_chi_hinh | dan → Tị → than → dan   | vòng hình lẫn nhau, ba chiều        |
| tuong_hinh     | suu, tuat, mui          | ba chi hình lẫn nhau                |
| vo_le_chi_hinh | ty ↔ mao                | hai chi hình nhau, hai chiều        |
| tu_hinh        | thin, ngo, dau, hoi     | tự hình chính mình khi gặp lại      |

```yaml
# TYPE: data | relationships
# SECTION: tam_hinh
tam_hinh:
  relation_type: tam_hinh
  meaning: tổn thương, rắc rối, hình phạt pháp luật
  groups:
    - loai: vo_on_chi_hinh
      participants: [dan, Tị, than]
      note: "Dần hình Tị, Tị hình Thân, Thân hình Dần — vòng hình ba chiều"
    - loai: tuong_hinh
      participants: [suu, tuat, mui]
      note: "Ba chi hình lẫn nhau"
    - loai: vo_le_chi_hinh
      participants: [ty, mao]
      note: "Tý hình Mão, Mão hình Tý — hình hai chiều"
    - loai: tu_hinh
      participants: [thin, ngo, dau, hoi]
      note: "Tự hình chính mình khi gặp lại địa chi giống mình"
```

## Principles

- Địa chi là nền tảng Lục hào: mỗi hào mang một địa chi xác định ngũ hành và trạng thái.
- Nguyệt lệnh (địa chi của tháng) là yếu tố vượng suy quan trọng nhất — xem thêm `ngu-hanh.md`.
- Nhật thần (địa chi của ngày) tác động trực tiếp: xung hoặc hợp với hào sẽ kích động hoặc hóa giải.
- Lục xung kích động hào: hào bị xung có thể chuyển từ tĩnh sang động (tùy ngữ cảnh vượng suy).
- Lục hợp có thể hóa giải xung hoặc tạo liên kết tốt giữa hai hào trong quẻ.
- Tam hợp cục làm thay đổi ngũ hành của hào — quan trọng khi xác định sinh khắc với Dụng thần.
- Tam hình thường mang nghĩa xấu: tai họa, kiện tụng, thương tích, trắc trở.

<!-- merged in YAML below -->
```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Địa chi là nền tảng Lục hào: mỗi hào mang một địa chi xác định ngũ hành và trạng thái."
  - id: p2
    rule: "Nguyệt lệnh (địa chi của tháng) là yếu tố vượng suy quan trọng nhất."
    see: ngu-hanh.md
  - id: p3
    rule: "Nhật thần (địa chi của ngày) tác động trực tiếp: xung hoặc hợp với hào sẽ kích động hoặc hóa giải."
  - id: p4
    rule: "Lục xung kích động hào: hào bị xung có thể chuyển từ tĩnh sang động (tùy ngữ cảnh vượng suy)."
  - id: p5
    rule: "Lục hợp có thể hóa giải xung hoặc tạo liên kết tốt giữa hai hào trong quẻ."
  - id: p6
    rule: "Tam hợp cục làm thay đổi ngũ hành của hào — quan trọng khi xác định sinh khắc với Dụng thần."
  - id: p7
    rule: "Tam hình thường mang nghĩa xấu: tai họa, kiện tụng, thương tích, trắc trở."
```

## Glossary

- nguyet_lenh: Địa chi của tháng bói — yếu tố sinh vượng quan trọng nhất.
- nhat_than: Địa chi của ngày bói — tác động trực tiếp lên các hào.
- luc_hop: 6 cặp địa chi hòa hợp nhau.
- luc_xung: 6 cặp địa chi xung khắc nhau — cách nhau 6 vị trí trong vòng 12 chi.
- tam_hop: 3 địa chi hội tụ thành một cục ngũ hành mới.
- tam_hinh: quan hệ hình hại giữa các địa chi.
- tu_hinh: địa chi tự hình chính mình khi gặp lại (Thìn, Ngọ, Dậu, Hợi).

<!-- merged in YAML below -->
```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: nguyet_lenh
    def: "Địa chi của tháng bói — yếu tố sinh vượng quan trọng nhất."
  - term: nhat_than
    def: "Địa chi của ngày bói — tác động trực tiếp lên các hào."
  - term: luc_hop
    def: "6 cặp địa chi hòa hợp nhau."
  - term: luc_xung
    def: "6 cặp địa chi xung khắc nhau — cách nhau 6 vị trí trong vòng 12 chi."
  - term: tam_hop
    def: "3 địa chi hội tụ thành một cục ngũ hành mới."
  - term: tam_hinh
    def: "Quan hệ hình hại giữa các địa chi."
  - term: tu_hinh
    def: "Địa chi tự hình chính mình khi gặp lại (Thìn, Ngọ, Dậu, Hợi)."
```
