# Dụng Thần: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: dung_than_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 07-dung-than.md | cut -c1-16
language: vi
domain: iching
topic: dung_than
status: active
last_updated: 2026-03-17
source_type: summary
parsing_hint:
  primary_sections:
    - schema
    - core_selection
    - luc_than_selection
    - dual_appearance_priority
    - principles
  preferred_lookup_keys:
    - scenario
    - dung_than
    - luc_than
    - priority
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
core_selection_fields:
  - scenario
  - dung_than
  - note

luc_than_selection_fields:
  - luc_than
  - human_scope
  - event_scope

dual_appearance_priority_fields:
  - priority
  - condition
  - selected_line
  - rationale
```

## Core Selection

| scenario | dung_than | note |
| --- | --- | --- |
| ban_than_suc_khoe_xuat_hanh_thang_bai | the_hao | Thế được sinh nhiều khắc ít là cát; bị khắc nhiều là hung. |
| doi_tuong_ngoai_khong_than | ung_hao | Dùng cho người ngoài, đối tác xa, đối thủ, hàng xóm. |

```yaml
# TYPE: data | core_selection
# SECTION: dung_than_core_selection
core_selection:
  - scenario: ban_than_suc_khoe_xuat_hanh_thang_bai
    dung_than: the_hao
    note: "Thế được sinh nhiều khắc ít là cát; bị khắc nhiều là hung."
  - scenario: doi_tuong_ngoai_khong_than
    dung_than: ung_hao
    note: "Dùng cho người ngoài, đối tác xa, đối thủ, hàng xóm."
```

## Selection By Lục Thân

| luc_than | human_scope | event_scope |
| --- | --- | --- |
| phu_mau | bo_me_ong_ba_truong_boi_thay_day | van_thu_giay_to_khe_uoc_xe_thuyen |
| the_tai | vo_ban_gai_bao_mau_nhan_vien_tam_thoi | tai_van_tien_bac_mua_ban |
| quan_quy | chong_lanh_dao_cap_tren | cong_viec_thang_tien_hoc_tap_ap_luc |
| tu_ton | con_chau | benh_con_cai_thu_cung |
| huynh_de | anh_em_ban_be_dong_nghiep | quan_he_ngang_hang_canh_tranh |

```yaml
# TYPE: data | luc_than_selection
# SECTION: dung_than_luc_than_selection
luc_than_selection:
  - luc_than: phu_mau
    human_scope:
      - bo_me
      - ong_ba
      - truong_boi
      - thay_day
    event_scope:
      - van_thu
      - giay_to
      - khe_uoc
      - xe_thuyen
  - luc_than: the_tai
    human_scope:
      - vo
      - ban_gai
      - bao_mau
      - nhan_vien_tam_thoi
    event_scope:
      - tai_van
      - tien_bac
      - mua_ban
  - luc_than: quan_quy
    human_scope:
      - chong
      - lanh_dao
      - cap_tren
    event_scope:
      - cong_viec
      - thang_tien
      - hoc_tap
      - ap_luc
  - luc_than: tu_ton
    human_scope:
      - con
      - chau
    event_scope:
      - benh_con_cai
      - thu_cung
  - luc_than: huynh_de
    human_scope:
      - anh_em
      - ban_be
      - dong_nghiep
    event_scope:
      - quan_he_ngang_hang
      - canh_tranh
```

## Dụng Thần Lưỡng Hiện (Dual Appearance)

| priority | condition | selected_line | rationale |
| --- | --- | --- | --- |
| 1 | mot_dong_mot_tinh | hao_dong | Hào động là điểm khởi biến, tín hiệu mạnh hơn. |
| 2 | cung_dong_hoac_cung_tinh_va_co_tuan_khong_nguyet_pha | hao_co_tuan_khong_hoac_nguyet_pha | Trạng thái đặc biệt thường là trọng tâm thông tin. |
| 3 | khong_co_khong_pha | hao_gap_xung_hoac_hop | Nhật/Nguyệt tác động trực tiếp lên hào trọng điểm. |
| 4 | khong_xung_hop_ro_rang | hao_lam_the_hoac_ung | Thế/Ứng là trục chính của quẻ. |
| 5 | khong_lam_the_ung | hao_xa_the_hoac_gan_ung | Dùng vị trí tương quan trong quẻ để ưu tiên. |
| special | dia_chi_hai_hao_giong_het | can_nhac_hao_vi_va_luc_than | Dùng thêm ngữ nghĩa hào vị/lục thần để chốt. |

```yaml
# TYPE: data | priority_rules
# SECTION: dual_appearance_priority
dual_appearance_priority:
  - priority: 1
    condition: mot_dong_mot_tinh
    selected_line: hao_dong
    rationale: "Hào động là điểm khởi biến, tín hiệu mạnh hơn."
  - priority: 2
    condition: cung_dong_hoac_cung_tinh_va_co_tuan_khong_nguyet_pha
    selected_line: hao_co_tuan_khong_hoac_nguyet_pha
    rationale: "Trạng thái đặc biệt thường là trọng tâm thông tin."
  - priority: 3
    condition: khong_co_khong_pha
    selected_line: hao_gap_xung_hoac_hop
    rationale: "Nhật/Nguyệt tác động trực tiếp lên hào trọng điểm."
  - priority: 4
    condition: khong_xung_hop_ro_rang
    selected_line: hao_lam_the_hoac_ung
    rationale: "Thế/Ứng là trục chính của quẻ."
  - priority: 5
    condition: khong_lam_the_ung
    selected_line: hao_xa_the_hoac_gan_ung
    rationale: "Dùng vị trí tương quan trong quẻ để ưu tiên."
  - priority: special
    condition: dia_chi_hai_hao_giong_het
    selected_line: can_nhac_hao_vi_va_luc_than
    rationale: "Dùng thêm ngữ nghĩa hào vị/lục thần để chốt."
```

## Principles

- Chọn đúng Dụng thần là bước quan trọng nhất trong toàn bộ quá trình luận quẻ.
- Luôn xác định rõ chủ thể cần xem trước khi chọn Dụng thần.
- Khi lưỡng hiện, ưu tiên hào động nhưng không tuyệt đối hóa; cần xét toàn cục.
- Trong trường hợp xung đột tín hiệu (ví dụ một hào động, một hào bị phá), có thể phân tích song song hai hào.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Chọn đúng Dụng thần là bước quan trọng nhất trong toàn bộ quá trình luận quẻ."
  - id: p2
    rule: "Luôn xác định rõ chủ thể cần xem trước khi chọn Dụng thần."
  - id: p3
    rule: "Khi lưỡng hiện, ưu tiên hào động nhưng không tuyệt đối hóa; cần xét toàn cục."
  - id: p4
    rule: "Trong trường hợp xung đột tín hiệu, có thể phân tích song song hai hào."
```

## Glossary

- dung_than: hào đại diện trực tiếp cho mục tiêu cần dự đoán.
- the_hao: chủ thể người hỏi hoặc phía chủ động trong quẻ.
- ung_hao: đối tượng bên ngoài hoặc phía đối ứng.
- luong_hien: có từ hai hào trở lên cùng có thể đóng vai trò Dụng thần.
- the_tai: 妻財 (thê tài) — Lục Thân đại diện vợ/bạn gái, tiền bạc, mua bán; khác hoàn toàn với the_hao (Thế hào).

```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: dung_than
    def: "Hào đại diện trực tiếp cho mục tiêu cần dự đoán."
  - term: the_hao
    def: "Chủ thể người hỏi hoặc phía chủ động trong quẻ."
  - term: ung_hao
    def: "Đối tượng bên ngoài hoặc phía đối ứng."
  - term: luong_hien
    def: "Có từ hai hào trở lên cùng có thể đóng vai trò Dụng thần."
  - term: the_tai
    def: "妻財 (thê tài) — Lục Thân đại diện vợ/bạn gái, tiền bạc, mua bán; KHÔNG phải the_hao (Thế hào)."
```