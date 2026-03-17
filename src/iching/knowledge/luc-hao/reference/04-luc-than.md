# Lục Thân: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: luc_than_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 04-luc-than.md | cut -c1-16
language: vi
domain: iching
topic: luc_than
status: active
last_updated: 2026-03-16
source_type: summary
note: >
  Lục Thân (六親) = Sáu mối quan hệ thân tộc — PHÂN BIỆT với Lục Thần (六神)
  ở file luc-than-6-gods.md. Cả hai phiên âm đều là "lục thần/thân" nhưng
  khác hoàn toàn về chức năng: Lục Thân xác định ĐỐI TƯỢNG luận đoán,
  Lục Thần xác định TÍNH CHẤT sự việc. Khi luận quẻ hoàn chỉnh phải kết hợp
  thêm Thế/Ứng ở file the-ung.md để biết hào nào là ta, hào nào là đối tượng đối ứng.
parsing_hint:
  primary_sections:
    - schema
    - rules
    - elements
    - relationships
    - principles
  preferred_lookup_keys:
    - code
    - name_vi
    - ngu_hanh_relation
```

## Schema

<!-- merged in YAML below -->
```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
element_fields:
  - code               # mã định danh ASCII không dấu
  - name_vi            # tên tiếng Việt có dấu
  - viet_tat           # viết tắt thường dùng trong luận đoán
  - ngu_hanh_relation  # quan hệ ngũ hành của hào so với Bản Cung
  - con_nguoi          # đại diện về con người
  - su_vat             # đại diện về sự vật / sự việc
  - co_the             # bộ phận cơ thể tương ứng
  - chu_thich          # bản chất cốt lõi (dùng để suy luận)
```

## Rules (Quy tắc xác định Lục Thân)

Lấy **ngũ hành của hào** (từ Địa chi nạp vào hào) so sánh với **ngũ hành của Bản Cung**:

| ngu_hanh_relation | code | name_vi |
| --- | --- | --- |
| Cùng ngũ hành với Bản Cung (ngang hàng) | huynh_de | Huynh đệ |
| Hào **sinh** Bản Cung (nuôi dưỡng ta) | phu_mau | Phụ mẫu |
| Bản Cung **sinh** hào (ta sinh ra) | tu_ton | Tử tôn |
| Hào **khắc** Bản Cung (kiềm tỏa ta) | quan_quy | Quan quỷ |
| Bản Cung **khắc** hào (ta đoạt lấy) | the_tai | Thê tài |

```yaml
# TYPE: data | rule_map
# SECTION: luc_than_rules
rules:
  - ngu_hanh_relation: cung_ngu_hanh
    description: Hào có ngũ hành bằng Bản Cung → Huynh đệ
    code: huynh_de
  - ngu_hanh_relation: hao_sinh_ban_cung
    description: Hào sinh Bản Cung → Phụ mẫu
    code: phu_mau
  - ngu_hanh_relation: ban_cung_sinh_hao
    description: Bản Cung sinh hào → Tử tôn
    code: tu_ton
  - ngu_hanh_relation: hao_khac_ban_cung
    description: Hào khắc Bản Cung → Quan quỷ
    code: quan_quy
  - ngu_hanh_relation: ban_cung_khac_hao
    description: Bản Cung khắc hào → Thê tài
    code: the_tai
```

## Elements

| code | name_vi | viet_tat | ngu_hanh_relation | con_nguoi | su_vat | co_the | chu_thich |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **huynh_de** | Huynh đệ | Huynh | cung_ngu_hanh | Anh chị em, bạn bè, đồng nghiệp, đối thủ cạnh tranh | Cạnh tranh, thị phi, hao tốn tiền bạc, cướp bóc | Cánh tay, chân, răng, dạ dày, vai | Bằng vai với ta / Cạnh tranh / Hao tài |
| **phu_mau** | Phụ mẫu | Phụ | hao_sinh_ban_cung | Bố mẹ, ông bà, thầy giáo, trưởng bối, cấp trên (sếp) | Nhà cửa, xe cộ, tàu máy bay, hợp đồng, thư từ, bằng cấp, quần áo, mưa tuyết | Đầu, mặt, ngực, lưng, bụng, mông | Sinh ra ta / Bao bọc ta / Thông tin |
| **tu_ton** | Tử tôn | Tử | ban_cung_sinh_hao | Con cái, cháu chắt, hậu bối, học trò, bác sĩ | Niềm vui, giải trí, thuốc chữa bệnh, bình an, đường xá, nắng | Mắt, tai, mũi, miệng, ruột, bộ phận sinh dục | Ta sinh ra / Thứ bậc kém ta / Phúc thần |
| **quan_quy** | Quan quỷ | Quan/Quỷ | hao_khac_ban_cung | Chồng (với nữ), nam giới, công an, chính quyền, kẻ xấu, trộm cướp, ma quỷ | Công danh, nghề nghiệp, bệnh tật, tai họa, lo âu, kiện tụng, virus | Ổ bệnh, tạp niệm | Khắc ta / Công việc / Tai họa |
| **the_tai** | Thê tài | Tài | ban_cung_khac_hao | Vợ (với nam), người yêu nữ, nô bộc, người hầu | Tiền bạc, tài sản, lương thực, hàng hóa, giá cả, đồ trang sức | Tóc, huyết dịch, mồ hôi, nước mắt | Ta sai khiến / Tiền bạc |

<!-- merged in YAML below -->
## Elements (YAML for extraction)

```yaml
# TYPE: data | core_elements
# SECTION: luc_than_data
luc_than:
  - code: huynh_de
    name_vi: Huynh đệ
    viet_tat: Huynh
    ngu_hanh_relation: cung_ngu_hanh
    con_nguoi: [anh_chi_em, ban_be, dong_nghiep, doi_thu_canh_tranh]
    su_vat: [canh_tranh, thi_phi, hao_ton_tien_bac, cuop_boc, danh_bac]
    co_the: [canh_tay, chan, rang, da_day, vai]
    chu_thich: "Bằng vai với ta / Cạnh tranh / Hao tài"

  - code: phu_mau
    name_vi: Phụ mẫu
    viet_tat: Phụ
    ngu_hanh_relation: hao_sinh_ban_cung
    con_nguoi: [bo_me, ong_ba, thay_giao, truong_boi, cap_tren]
    su_vat: [nha_cua, xe_co, tau_may_bay, hop_dong, thu_tu, bang_cap, quan_ao, mua_tuyet]
    co_the: [dau, mat, nguc, lung, bung, mong]
    chu_thich: "Sinh ra ta / Bao bọc ta / Thông tin"

  - code: tu_ton
    name_vi: Tử tôn
    viet_tat: Tử
    ngu_hanh_relation: ban_cung_sinh_hao
    con_nguoi: [con_cai, chau_chat, hau_boi, hoc_tro, bac_si, linh]
    su_vat: [niem_vui, giai_tri, thuoc_chua_benh, binh_an, duong_xa, nang]
    co_the: [mat, tai, mui, mieng, ruot, bo_phan_sinh_duc]
    chu_thich: "Ta sinh ra / Thứ bậc kém ta / Phúc thần (khắc Quan quỷ)"

  - code: quan_quy
    name_vi: Quan quỷ
    viet_tat: Quan
    ngu_hanh_relation: hao_khac_ban_cung
    con_nguoi: [chong_voi_nu, cong_an, chinh_quyen, ke_xau, trom_cuop, ma_quy]
    su_vat: [cong_danh, nghe_nghiep, benh_tat, tai_hoa, lo_au, kien_tung, virus]
    co_the: [o_benh, tap_niem]
    chu_thich: "Khắc ta / Công việc / Tai họa"

  - code: the_tai
    name_vi: Thê tài
    viet_tat: Tài
    ngu_hanh_relation: ban_cung_khac_hao
    con_nguoi: [vo_voi_nam, nguoi_yeu_nu, no_boc, nguoi_hau]
    su_vat: [tien_bac, tai_san, luong_thuc, hang_hoa, gia_ca, do_trang_suc]
    co_the: [toc, huyet_dich, mo_hoi, nuoc_mat]
    chu_thich: "Ta sai khiến / Tiền bạc"
```

## Relationships

### Tương sinh của Lục Thân

> Tử tôn → Thê tài → Quan quỷ → Phụ mẫu → Huynh đệ → Tử tôn (vòng tròn)

| from | to | explanation |
| --- | --- | --- |
| tu_ton | the_tai | Niềm vui, sáng tạo sinh ra tiền bạc. |
| the_tai | quan_quy | Dùng tiền bạc cầu công danh, chức vụ. |
| quan_quy | phu_mau | Chức vụ, quyền lực bảo vệ nhà cửa, văn bằng. |
| phu_mau | huynh_de | Cha mẹ nuôi dưỡng anh em. |
| huynh_de | tu_ton | Anh em cùng bảo lo cho con cháu. |

### Tương khắc của Lục Thân

> Tử tôn ⊣ Quan quỷ ⊣ Huynh đệ ⊣ Thê tài ⊣ Phụ mẫu ⊣ Tử tôn (vòng tròn)

| from | to | explanation |
| --- | --- | --- |
| tu_ton | quan_quy | Thuốc tiêu trừ bệnh tật; con cái chống đối quan lại. |
| quan_quy | huynh_de | Áp lực công việc, chính quyền trừng trị kẻ xấu. |
| huynh_de | the_tai | Bạn bè làm hao tán tiền bạc, tài sản. |
| the_tai | phu_mau | Tiền bạc làm ảnh hưởng danh dự, nhà cửa, việc học. |
| phu_mau | tu_ton | Kỷ luật cha mẹ kiềm chế sự vui chơi của con cái. |

<!-- merged in YAML below -->
```yaml
# TYPE: data | relationships
# SECTION: luc_than_relationships
luc_than_tuong_sinh:
  - { from: tu_ton,   to: the_tai,  explanation: "Niềm vui, sáng tạo sinh ra tiền bạc." }
  - { from: the_tai,  to: quan_quy, explanation: "Dùng tiền bạc cầu công danh, chức vụ." }
  - { from: quan_quy, to: phu_mau,  explanation: "Chức vụ bảo vệ nhà cửa, văn bằng." }
  - { from: phu_mau,  to: huynh_de, explanation: "Cha mẹ nuôi dưỡng anh em." }
  - { from: huynh_de, to: tu_ton,   explanation: "Anh em bảo lo cho con cháu." }

luc_than_tuong_khac:
  - { from: tu_ton,   to: quan_quy, explanation: "Thuốc tiêu trừ bệnh tật; con cái chống đối quan lại." }
  - { from: quan_quy, to: huynh_de, explanation: "Áp lực công việc, chính quyền trừng trị kẻ xấu." }
  - { from: huynh_de, to: the_tai,  explanation: "Bạn bè làm hao tán tiền bạc, tài sản." }
  - { from: the_tai,  to: phu_mau,  explanation: "Tiền bạc ảnh hưởng danh dự, nhà cửa, việc học." }
  - { from: phu_mau,  to: tu_ton,   explanation: "Kỷ luật cha mẹ kiềm chế vui chơi của con cái." }
```

## Principles

- An Lục Thân dựa hoàn toàn vào ngũ hành của **Bản Cung** (quẻ chủ) — không dùng quẻ biến.
- Sau khi an Lục Thân, phải đặt từng hào vào trục **Thế / Ứng** để biết vai diễn đó thuộc về ta hay thuộc về đối phương; xem `the-ung.md`.
- **Dụng thần** là hào Lục Thân tương ứng với nội dung câu hỏi — phải chọn đúng trước khi luận đoán.
- Hào **Tử tôn** động thường có tác dụng giải trừ tai họa, chữa bệnh (vì khắc Quan quỷ).
- Hào **Huynh đệ** vượng thường báo hiệu hao tài, khó giữ tiền bạc.
- Hào **Quan quỷ** với nam giới thường chỉ áp lực công việc/tai họa; với nữ giới chỉ người chồng.
- Hào **Thê tài** với nam chỉ vợ/tiền; với nữ chỉ tiền bạc (không chỉ chồng).


<!-- merged in YAML below -->
```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "An Luc Than dua hoan toan vao ngu hanh cua Ban Cung (que chu) — khong dung que bien."
  - id: p2
    rule: "Sau khi an Luc Than, dat tung hao vao truc The/Ung de biet vai dien thuoc ve ta hay doi phuong."
    see: the-ung.md
  - id: p3
    rule: "Dung than la hao Luc Than tuong ung voi noi dung cau hoi — phai chon dung truoc khi luan doan."
  - id: p4
    rule: "Hao Tu ton dong thuong giai tru tai hoa, chua benh (vi khac Quan quy)."
  - id: p5
    rule: "Hao Huynh de vuong thuong bao hieu hao tai, kho giu tien bac."
  - id: p6
    rule: "Hao Quan quy voi nam chu ap luc cong viec/tai hoa; voi nu chi nguoi chong."
  - id: p7
    rule: "Hao The tai voi nam chi vo/tien; voi nu chi tien bac (khong chi chong)."
```

## Glossary

- ban_cung: Quẻ chủ (bản cung) — nguồn gốc so sánh ngũ hành để xác định Lục Thân.
- dung_than: Hào Lục Thân được chọn làm mục tiêu luận đoán theo nội dung câu hỏi.
- luc_than: Hệ thống 5 danh hiệu vai diễn của các hào — Huynh đệ, Phụ mẫu, Tử tôn, Quan quỷ, Thê tài.
- the_ung: Trục chủ-khách của quẻ; dùng để biết Lục Thân nào đang đứng ở vị trí ta và vị trí đối ứng.
- phuc_than: Biệt danh của Tử tôn — vì khắc Quan quỷ (tai họa, bệnh tật) nên là thần bình an.


<!-- merged in YAML below -->
```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: ban_cung
    def: "Que chu (ban cung) — nguon goc so sanh ngu hanh de xac dinh Luc Than."
  - term: dung_than
    def: "Hao Luc Than duoc chon lam muc tieu luan doan theo noi dung cau hoi."
  - term: luc_than
    def: "He thong 5 danh hieu vai dien cua cac hao: Huynh de, Phu mau, Tu ton, Quan quy, The tai."
  - term: the_ung
    def: "Truc chu-khach cua que; dung de biet Luc Than nao dang o vi tri ta va doi phuong."
  - term: phuc_than
    def: "Biet danh cua Tu ton — vi khac Quan quy (tai hoa, benh tat) nen la than binh an."
```
