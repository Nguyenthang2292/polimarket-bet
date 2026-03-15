# Ngũ Hành: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
id: ngu_hanh_reference_v1
language: vi
domain: iching
topic: ngu_hanh
status: active
last_updated: 2026-03-15
source_type: summary
parsing_hint:
  primary_sections:
    - schema
    - elements
    - relationships
    - principles
  preferred_relation_keys:
    - relation
    - from
    - to
```

## Schema

```yaml
element_fields:
  - code
  - name_vi
  - core_properties
  - examples
  - color
  - direction

relationship_fields:
  - relation
  - from
  - to
  - explanation
```

## Elements

| code | name_vi | core_properties | examples | color | direction |
| --- | --- | --- | --- | --- | --- |
| thuy | Thủy | rét lạnh; hướng xuống; ẩm ướt; tưới nhuần | nước; mưa; tuyết; đêm; băng | đen | bắc |
| hoa | Hỏa | ấm áp; sáng ngời; hướng lên; bốc lên | ngọn lửa; ánh sáng; mùa hè | đỏ | nam |
| moc | Mộc | sinh sôi; nhu hòa; giãn ra | thực vật; cây cối; mùa xuân; sáng sớm | xanh | đông |
| kim | Kim | thanh lương; sạch sẽ; thu liễm | kim loại; mùa thu | trắng | tây |
| tho | Thổ | sinh dưỡng; sinh hóa; thu nạp; biến hóa | đất; núi; trung ương | vàng | trung tâm |

## Relationships

### Tương sinh

| relation | from | to | explanation |
| --- | --- | --- | --- |
| tuong_sinh | thuy | moc | Nước tưới cây cối tươi tốt. |
| tuong_sinh | moc | hoa | Gỗ cháy tạo ra lửa. |
| tuong_sinh | hoa | tho | Lửa thiêu vật chất thành tro đất. |
| tuong_sinh | tho | kim | Kim loại được khai thác từ trong đất. |
| tuong_sinh | kim | thuy | Kim loại nóng chảy thành lỏng hoặc đọng hơi nước trên bề mặt. |

### Tương khắc

| relation | from | to | explanation |
| --- | --- | --- | --- |
| tuong_khac | thuy | hoa | Nước dập tắt lửa. |
| tuong_khac | hoa | kim | Lửa làm nóng chảy kim loại. |
| tuong_khac | kim | moc | Dao kéo kim loại chặt được cây. |
| tuong_khac | moc | tho | Cây đâm rễ xuyên đất cát. |
| tuong_khac | tho | thuy | Đất đắp đê có thể ngăn dòng nước. |

## Relationships (YAML for extraction)

```yaml
relationships:
  - relation: tuong_sinh
    from: thuy
    to: moc
    explanation: Nước tưới cây cối tươi tốt.
  - relation: tuong_sinh
    from: moc
    to: hoa
    explanation: Gỗ cháy tạo ra lửa.
  - relation: tuong_sinh
    from: hoa
    to: tho
    explanation: Lửa thiêu vật chất thành tro đất.
  - relation: tuong_sinh
    from: tho
    to: kim
    explanation: Kim loại được khai thác từ trong đất.
  - relation: tuong_sinh
    from: kim
    to: thuy
    explanation: Kim loại nóng chảy thành lỏng hoặc đọng hơi nước trên bề mặt.

  - relation: tuong_khac
    from: thuy
    to: hoa
    explanation: Nước dập tắt lửa.
  - relation: tuong_khac
    from: hoa
    to: kim
    explanation: Lửa làm nóng chảy kim loại.
  - relation: tuong_khac
    from: kim
    to: moc
    explanation: Dao kéo kim loại chặt được cây.
  - relation: tuong_khac
    from: moc
    to: tho
    explanation: Cây đâm rễ xuyên đất cát.
  - relation: tuong_khac
    from: tho
    to: thuy
    explanation: Đất đắp đê có thể ngăn dòng nước.
```

## Vượng Suy Theo Mùa (旺相休囚死)

Mỗi ngũ hành có sức lực khác nhau tùy theo mùa hiện tại (xác định qua Nguyệt lệnh).
Năm mức độ từ mạnh đến yếu: **Vượng → Tướng → Hưu → Tù → Tử**.

| mua   | vuong | tuong | huu  | tu   | tu_  |
| ----- | ----- | ----- | ---- | ---- | ---- |
| xuan  | moc   | hoa   | thuy | kim  | tho  |
| ha    | hoa   | tho   | moc  | thuy | kim  |
| thu   | kim   | thuy  | tho  | hoa  | moc  |
| dong  | thuy  | moc   | kim  | tho  | hoa  |
| tu_quy| tho   | kim   | hoa  | moc  | thuy |

> **Tứ Quý** (tu_quy): 18 ngày cuối mỗi mùa, ứng với tháng Thìn/Mùi/Tuất/Sửu — Thổ trở nên vượng.

```yaml
vuong_suy:
  levels:
    - { rank: 1, code: vuong,  meaning: "Ngũ hành của mùa — mạnh nhất, được sinh vượng" }
    - { rank: 2, code: tuong,  meaning: "Ngũ hành được mùa sinh ra — mạnh thứ hai" }
    - { rank: 3, code: huu,    meaning: "Ngũ hành đã sinh ra mùa — đang nghỉ, trung bình" }
    - { rank: 4, code: tu,     meaning: "Ngũ hành bị mùa khắc — bị kiềm chế, yếu" }
    - { rank: 5, code: tu_,    meaning: "Ngũ hành khắc mùa nhưng không thắng — yếu nhất" }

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
      note: "18 ngày cuối mỗi mùa — Thổ trở nên vượng"
      vuong: tho
      tuong: kim
      huu: hoa
      tu: moc
      tu_: thuy
```

## Principles

- Tương sinh và tương khắc cùng tồn tại để duy trì cân bằng động.
- Nếu chỉ có tương sinh: hệ có thể phát triển quá mức và mất ổn định.
- Nếu chỉ có tương khắc: hệ có thể bị ức chế, thiếu khả năng sinh hóa.
- Cân bằng giữa hai quy luật là điều kiện cho biến hóa và phát triển bền vững.

## Glossary

- tuong_sinh: quan hệ thúc đẩy, nuôi dưỡng, làm phát triển.
- tuong_khac: quan hệ kiềm chế, điều tiết, hạn chế phát triển quá mức.
- balance: trạng thái cân bằng động giữa sinh và khắc.
- vuong: ngũ hành của mùa — sức lực cực mạnh.
- tuong: ngũ hành được mùa sinh — sức lực mạnh.
- huu: ngũ hành đã sinh mùa — đang nghỉ, sức lực trung bình.
- tu: ngũ hành bị mùa khắc — sức lực yếu.
- tu_: ngũ hành khắc mùa nhưng không thắng được — sức lực yếu nhất.
- nguyet_lenh: Địa chi của tháng bói — xác định mùa, từ đó suy ra vượng suy của mọi ngũ hành.