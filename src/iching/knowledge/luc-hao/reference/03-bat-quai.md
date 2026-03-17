# Bát Quái: dữ liệu chuẩn hóa cho agent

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
parsing_hint:
  primary_sections:
    - schema
    - elements
    - hao_dong_tinh
    - cung_phan
    - principles
  preferred_lookup_keys:
    - code
    - name_vi
    - ngu_hanh
    - ky_hieu
  important: >
    Trong Lục hào, biết một quẻ thuộc CUNG nào là bắt buộc để xác định
    ngũ hành của quẻ và an Lục Thân. Tất cả quẻ trong cùng một cung
    mang ngũ hành của cung đó.
```

## Schema

```yaml
element_fields:
  - code        # mã định danh ASCII không dấu
  - name_vi     # tên tiếng Việt có dấu
  - ky_hieu     # ký hiệu Unicode (☰☱☲...)
  - ngu_hanh    # ngũ hành: moc | hoa | tho | kim | thuy
  - tuong       # tượng tự nhiên
  - phuong_vi   # phương vị
  - gia_dinh    # thành viên gia đình đại diện
  - co_the      # bộ phận cơ thể
  - noi_tang    # nội tạng

cung_fields:
  - cung_code   # mã cung (trùng với quẻ đơn đại diện)
  - ngu_hanh    # ngũ hành của cung
  - danh_sach   # 8 quẻ trong cung theo thứ tự
  - vi_tri      # vị trí quẻ trong cung (bat_thuan → quy_hon)

hao_state_fields:
  - ket_qua_tung    # kết quả số mặt chữ / mặt không chữ
  - ten_hao         # thiếu dương | thiếu âm | lão dương | lão âm
  - ky_hieu_goc     # ký hiệu khi ghi quẻ chủ
  - dong_tinh       # dong | tinh
  - bien_thanh      # hào biến thành gì ở quẻ biến
``` 

## Elements (Bát Quái đơn)

| code | name_vi | ky_hieu | ngu_hanh | tuong | phuong_vi | gia_dinh | co_the | noi_tang |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **can** | Càn | ☰ | kim | Trời (Thiên) | tay_bac | Cha | Đầu | Phổi, đại tràng |
| **khon** | Khôn | ☷ | tho | Đất (Địa) | tay_nam | Mẹ | Bụng | Lá lách, dạ dày |
| **chan** | Chấn | ☳ | moc | Sấm (Lôi) | dong | Trưởng nam | Chân | Gan |
| **ton** | Tốn | ☴ | moc | Gió (Phong) | dong_nam | Trưởng nữ | Đùi (Cổ) | Gan |
| **Khảm** | Khảm | ☵ | thuy | Nước (Thủy) | bac | Nam giữa | Tai | Thận, bàng quang |
| **ly** | Ly | ☲ | hoa | Lửa (Hỏa) | nam | Nữ giữa | Mắt | Tim, ruột non |
| **can_son** | Cấn | ☶ | tho | Núi (Sơn) | dong_bac | Nam út | Tay | Lá lách, dạ dày |
| **doai** | Đoài | ☱ | kim | Đầm (Trạch) | tay | Nữ út | Miệng | Phổi, đại tràng |

> **Khẩu quyết nhớ hình:** Càn 3 liền · Khôn 6 đoạn · Chấn nằm ngửa · Cấn bát úp · Khảm trong đầy · Ly trong rỗng · Tốn dưới thiếu · Đoài trên thiếu.

<!-- merged in YAML below -->
## Elements (YAML for extraction)

```yaml
bat_quai:
  - { code: can,     name_vi: Càn,  ky_hieu: "☰", ngu_hanh: kim,  tuong: Thiên, phuong_vi: tay_bac,  gia_dinh: Cha,        co_the: Đầu,       noi_tang: [phoi, dai_trang] }
  - { code: khon,    name_vi: Khôn, ky_hieu: "☷", ngu_hanh: tho,  tuong: Địa,   phuong_vi: tay_nam,  gia_dinh: Mẹ,         co_the: Bụng,      noi_tang: [la_lach, da_day] }
  - { code: chan,    name_vi: Chấn, ky_hieu: "☳", ngu_hanh: moc,  tuong: Lôi,   phuong_vi: dong,     gia_dinh: Trưởng_nam, co_the: Chân,      noi_tang: [gan] }
  - { code: ton,     name_vi: Tốn,  ky_hieu: "☴", ngu_hanh: moc,  tuong: Phong, phuong_vi: dong_nam, gia_dinh: Trưởng_nữ,  co_the: Đùi,       noi_tang: [gan] }
  - { code: Khảm,    name_vi: Khảm, ky_hieu: "☵", ngu_hanh: thuy, tuong: Thủy,  phuong_vi: bac,      gia_dinh: Nam_giữa,   co_the: Tai,       noi_tang: [than, bang_quang] }
  - { code: ly,      name_vi: Ly,   ky_hieu: "☲", ngu_hanh: hoa,  tuong: Hỏa,   phuong_vi: nam,      gia_dinh: Nữ_giữa,   co_the: Mắt,       noi_tang: [tim, ruot_non] }
  - { code: can_son, name_vi: Cấn,  ky_hieu: "☶", ngu_hanh: tho,  tuong: Sơn,   phuong_vi: dong_bac, gia_dinh: Nam_út,     co_the: Tay,       noi_tang: [la_lach, da_day] }
  - { code: doai,    name_vi: Đoài, ky_hieu: "☱", ngu_hanh: kim,  tuong: Trạch, phuong_vi: tay,      gia_dinh: Nữ_út,      co_the: Miệng,     noi_tang: [phoi, dai_trang] }
```

## Hào Động / Tĩnh

Đây là phần bắt buộc để **lập quẻ bằng ba đồng xu**. Không có quy tắc này thì không thể xác định:

- quẻ chủ
- hào nào động, hào nào tĩnh
- quẻ biến sau khi hào động chuyển hóa

### Quy tắc gieo

- Dùng **3 đồng xu** cho mỗi lần gieo.
- Quy ước theo bản gốc:
  - **mặt có chữ = Âm**
  - **mặt không chữ = Dương**
- Gieo **6 lần**, ghi **từ dưới lên trên**: hào 1 đến hào 6.

### Bảng xác định hào

| ket_qua_tung | ten_hao | ky_hieu_goc | dong_tinh | bien_thanh |
| --- | --- | --- | --- | --- |
| 1 không chữ, 2 chữ | Thiếu dương | `---` | tinh | giữ nguyên dương |
| 1 chữ, 2 không chữ | Thiếu âm | `- -` | tinh | giữ nguyên âm |
| 3 không chữ | Lão dương | `O` | dong | biến thành âm |
| 3 chữ | Lão âm | `X` | dong | biến thành dương |

### Diễn giải thao tác

- **Thiếu dương** và **Thiếu âm** là hào tĩnh: chỉ dùng để lập **quẻ chủ**.
- **Lão dương** và **Lão âm** là hào động:
  - trước hết ghi vào **quẻ chủ**
  - sau đó đổi sang tính đối lập để tạo **quẻ biến**
- Quy tắc biến:
  - dương động → âm
  - âm động → dương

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

## Cung Phân (Bát Quái Phân Cung — 64 Quẻ)

64 quẻ được chia thành 8 cung, mỗi cung có 8 quẻ. **Tất cả quẻ trong cùng cung mang ngũ hành của cung đó.**

### Thứ tự vị trí quẻ trong mỗi cung

| thu_tu | vi_tri | ghi_chu |
| --- | --- | --- |
| 1 | bat_thuan | Quẻ chủ của cung (thượng hạ đồng nhất) |
| 2 | nhat_the | Biến hào 1 |
| 3 | nhi_the | Biến hào 2 |
| 4 | tam_the | Biến hào 3 |
| 5 | tu_the | Biến hào 4 |
| 6 | ngu_the | Biến hào 5 |
| 7 | du_hon | Quẻ thứ bảy trong cung |
| 8 | quy_hon | Quẻ cuối cùng của cung |

### Danh sách 64 quẻ theo 8 cung

| cung_code | ngu_hanh | danh_sach_8_que |
| --- | --- | --- |
| **can** | kim | Càn, Cấu, Độn, Bĩ, Quan, Bác, Tấn, Đại Hữu |
| **doai** | kim | Đoài, Khốn, Tụy, Hàm, Kiển, Khiêm, Tiểu Quá, Quy Muội |
| **ly** | hoa | Ly, Lữ, Đỉnh, Vị Tế, Mông, Hoán, Tụng, Đồng Nhân |
| **chan** | moc | Chấn, Dự, Giải, Hằng, Thăng, Tỉnh, Đại Quá, Tùy |
| **ton** | moc | Tốn, Tiểu Súc, Gia Nhân, Ích, Vô Vọng, Phệ Hạp, Di, Cổ |
| **Khảm** | thuy | Khảm, Tiết, Truân, Ký Tế, Cách, Phong, Minh Di, Sư |
| **can_son** | tho | Cấn, Bí, Đại Súc, Tổn, Khuê, Lý, Trung Phu, Tiệm |
| **khon** | tho | Khôn, Phục, Lâm, Thái, Đại Tráng, Quái, Nhu, Tỷ |


<!-- merged in YAML below -->
```yaml
# TYPE: data | cung_map
# SECTION: cung_phan_64
cung_phan:
  - cung_code: can
    ngu_hanh: kim
    danh_sach: [Càn, Cấu, Độn, Bĩ, Quan, Bác, Tấn, Đại_Hữu]
  - cung_code: doai
    ngu_hanh: kim
    danh_sach: [Đoài, Khốn, Tụy, Hàm, Kiển, Khiêm, Tiểu_Quá, Quy_Muội]
  - cung_code: ly
    ngu_hanh: hoa
    danh_sach: [Ly, Lữ, Đỉnh, Vị_Tế, Mông, Hoán, Tụng, Đồng_Nhân]
  - cung_code: chan
    ngu_hanh: moc
    danh_sach: [Chấn, Dự, Giải, Hằng, Thăng, Tỉnh, Đại_Quá, Tùy]
  - cung_code: ton
    ngu_hanh: moc
    danh_sach: [Tốn, Tiểu_Súc, Gia_Nhân, Ích, Vô_Vọng, Phệ_Hạp, Di, Cổ]
  - cung_code: Khảm
    ngu_hanh: thuy
    danh_sach: [Khảm, Tiết, Truân, Ký_Tế, Cách, Phong, Minh_Di, Sư]
  - cung_code: can_son
    ngu_hanh: tho
    danh_sach: [Cấn, Bí, Đại_Súc, Tổn, Khuê, Lý, Trung_Phu, Tiệm]
  - cung_code: khon
    ngu_hanh: tho
    danh_sach: [Khôn, Phục, Lâm, Thái, Đại_Tráng, Quái, Nhu, Tỷ]
```

## Principles

- Hào Dương = vạch liền (——); Hào Âm = vạch đứt (— —).
- Hào động là chìa khóa sinh ra **quẻ biến**; nếu không có hào động thì chỉ có quẻ chủ.
- Mỗi quẻ trùng điệp (trọng quẻ) gồm 6 hào: **Nội quái** (quẻ hạ — 3 hào dưới) + **Ngoại quái** (quẻ thượng — 3 hào trên).
- Xác định Cung là bước bắt buộc để biết ngũ hành của quẻ → dùng khi an Lục Thân.
- Trình tự tối thiểu để lập quẻ: ghi 6 hào từ dưới lên → xác định hào động/tĩnh → lập quẻ chủ → lập quẻ biến → xác định bản cung.
- Quẻ Du Hồn (vị trí 7) và Quy Hồn (vị trí 8) có đặc điểm luận đoán riêng về sự di chuyển/trở về.
- Lưu ý: `can_son` (Cấn ☶ — Núi) và `can` (Càn ☰ — Trời) là hai quẻ khác nhau, cùng phiên âm "Cấn/Càn" dễ nhầm — phân biệt qua ký hiệu Unicode hoặc ngũ hành (Cấn = Thổ, Càn = Kim).


<!-- merged in YAML below -->
```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Hao Duong = vach lien (——); Hao Am = vach dut (— —)."
  - id: p2
    rule: "Hao dong la chia khoa sinh ra que bien; neu khong co hao dong thi chi co que chu."
  - id: p3
    rule: "Moi que trong diep gom 6 hao: Noi quai (3 hao duoi) + Ngoai quai (3 hao tren)."
  - id: p4
    rule: "Xac dinh Cung la buoc bat buoc de biet ngu hanh cua que — dung khi an Luc Than."
  - id: p5
    rule: "Trinh tu lap que: ghi 6 hao tu duoi len → hao dong/tinh → que chu → que bien → ban cung."
  - id: p6
    rule: "Que Du Hon (vi tri 7) va Quy Hon (vi tri 8) co dac diem luan doan rieng."
  - id: p7
    rule: "can_son (Can son — Tho) va can (Can — Kim) la hai que khac nhau, tranh nham lan."
```
## Glossary

- ban_cung: Cung chủ của quẻ — xác định ngũ hành để an Lục Thân.
- bat_thuan: Quẻ chủ (quẻ số 1 trong cung) — thượng hạ đồng nhất (cùng một quẻ đơn).
- du_hon: Quẻ số 7 trong cung — biểu thị sự di chuyển, lưu lạc, bất ổn.
- quy_hon: Quẻ số 8 trong cung — biểu thị trở về, kết thúc.
- noi_quai: Quẻ hạ (3 hào dưới) của trọng quẻ.
- ngoai_quai: Quẻ thượng (3 hào trên) của trọng quẻ.
- hao_dong: Hào lão âm hoặc lão dương — sẽ biến sang trạng thái đối lập để tạo quẻ biến.
- hao_tinh: Hào thiếu âm hoặc thiếu dương — không biến.
- que_chu: Quẻ ban đầu ghi được từ 6 lần gieo.
- que_bien: Quẻ tạo ra sau khi đổi các hào động.
- the_hao: Vị trí thế quẻ trong cung (nhat_the đến ngu_the) — liên quan đến hào Thế và hào Ứng.


<!-- merged in YAML below -->
```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: ban_cung
    def: "Cung chu cua que — xac dinh ngu hanh de an Luc Than."
  - term: bat_thuan
    def: "Que chu (que so 1 trong cung) — thuong ha dong nhat."
  - term: du_hon
    def: "Que so 7 trong cung — bieu thi su di chuyen, luu lac, bat on."
  - term: quy_hon
    def: "Que so 8 trong cung — bieu thi tro ve, ket thuc."
  - term: noi_quai
    def: "Que ha (3 hao duoi) cua trong que."
  - term: ngoai_quai
    def: "Que thuong (3 hao tren) cua trong que."
  - term: hao_dong
    def: "Hao lao am hoac lao duong — se bien sang trang thai doi lap de tao que bien."
  - term: hao_tinh
    def: "Hao thieu am hoac thieu duong — khong bien."
  - term: que_chu
    def: "Que ban dau ghi duoc tu 6 lan gieo."
  - term: que_bien
    def: "Que tao ra sau khi doi cac hao dong."
  - term: the_hao
    def: "Vi tri the que trong cung (nhat_the den ngu_the) — lien quan den hao The va hao Ung."
```
