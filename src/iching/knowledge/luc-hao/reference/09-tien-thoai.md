# Tiến Thần - Thoái Thần: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: tien_thoai_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 09-tien-thoai.md | cut -c1-16
language: vi
domain: iching
topic: tien_than_thoai_than
status: active
last_updated: 2026-03-17
source_type: summary
source_coverage:
  primary_source: "Tiến Thần Thoái Thần — Lục Hào truyền thống"
  direct_from_source: true
  normalized_or_inferred_structure: false
parsing_hint:
  primary_sections:
    - schema
    - transformation_pairs
    - interpretation
    - exceptions
    - timing_rules
    - principles
  preferred_lookup_keys:
    - ngu_hanh
    - tien_than
    - thoai_than
    - state
    - timing
```

## Retrieval Notes

```yaml
# TYPE: metadata | retrieval_config
verified_from: "Tiến Thần Thoái Thần — Lục Hào truyền thống"
recommended_chunk_units:
  - transformation_pairs
  - interpretation_by_target
  - context_exceptions
  - timing_rules
retrieval_aliases:
  - tien than thoai than
  - tiến thần thoái thần
  - advancing retreating god
should_link_with:
  - 00-ngu-hanh.md
  - 02-dia-chi.md
  - 13-suy-vuong-cua-hao.md
  - 17-sinh-khac-hao-dong-tinh.md
caution: >
  Tiến/Thoái là xu hướng biến hóa của hào động — phải kết hợp với vượng suy
  và bối cảnh câu hỏi. Không áp dụng máy móc.
```

## Source Boundary

File này sở hữu toàn bộ bảng cặp Tiến/Thoái thần, quy tắc giải nghĩa và timing ứng nghiệm.

```yaml
# TYPE: metadata | source_boundary
owns:
  - tien_than_thoai_than_pair_map
  - interpretation_rules_for_advance_retreat
  - timing_impact_rules
delegates_to:
  13-suy-vuong-cua-hao.md: vuong_suy_assessment
  17-sinh-khac-hao-dong-tinh.md: hao_dong_interaction
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
transformation_fields:
  - ngu_hanh
  - tien_than
  - thoai_than

interpretation_fields:
  - target_type
  - tien_than_effect
  - thoai_than_effect

timing_fields:
  - mode
  - state
  - timing
```

## Core Concept

- tien_than: hào động hóa theo chiều tiến của địa chi cùng ngũ hành, tượng phát triển.
- thoai_than: hào động hóa theo chiều lùi của địa chi cùng ngũ hành, tượng suy giảm.
- Quy tắc xác định dựa trên trình tự 12 địa chi và cặp biến cùng ngũ hành.

## Transformation Pairs

| ngu_hanh | tien_than | thoai_than |
| --- | --- | --- |
| moc | dan_to_mao | mao_to_dan |
| hoa | ti_to_ngo | ngo_to_ti |
| kim | than_to_dau | dau_to_than |
| thuy | hoi_to_ty | ty_to_hoi |
| tho | suu_to_thin_to_mui_to_tuat_to_suu | tuat_to_mui_to_thin_to_suu_to_tuat |

```yaml
# TYPE: data | transformation_pairs
# SECTION: tien_thoai_pairs
transformation_pairs:
  - ngu_hanh: moc
    tien_than: dan_to_mao
    thoai_than: mao_to_dan
  - ngu_hanh: hoa
    tien_than: ti_to_ngo
    thoai_than: ngo_to_ti
  - ngu_hanh: kim
    tien_than: than_to_dau
    thoai_than: dau_to_than
  - ngu_hanh: thuy
    tien_than: hoi_to_ty
    thoai_than: ty_to_hoi
  - ngu_hanh: tho
    tien_than:
      - suu_to_thin
      - thin_to_mui
      - mui_to_tuat
      - tuat_to_suu
    thoai_than:
      - tuat_to_mui
      - mui_to_thin
      - thin_to_suu
      - suu_to_tuat
```

## Interpretation By Target Type

| target_type | tien_than_effect | thoai_than_effect |
| --- | --- | --- |
| dung_than_or_nguyen_than | cat_tang_luc_phat_trien | hung_suy_giam_ket_qua |
| ky_than_or_cuu_than | hung_nguy_co_tang | cat_nguy_co_giam |

```yaml
# TYPE: data | interpretation
# SECTION: interpretation_by_target
interpretation_by_target:
  - target_type: dung_than_or_nguyen_than
    tien_than_effect: cat_tang_luc_phat_trien
    thoai_than_effect: hung_suy_giam_ket_qua
  - target_type: ky_than_or_cuu_than
    tien_than_effect: hung_nguy_co_tang
    thoai_than_effect: cat_nguy_co_giam
```

## Context Exceptions

| scenario | tien_than_effect | thoai_than_effect |
| --- | --- | --- |
| mat_do_nguoi_lac | xau_di_xa_hon | tot_co_the_quay_ve |
| mau_thuan_chia_tay | xau_ran_nut_tram_trong_hon | tot_de_hoa_giai_tai_hop |

```yaml
# TYPE: data | exceptions
# SECTION: context_exceptions
context_exceptions:
  - scenario: mat_do_nguoi_lac
    tien_than_effect: xau_di_xa_hon
    thoai_than_effect: tot_co_the_quay_ve
  - scenario: mau_thuan_chia_tay
    tien_than_effect: xau_ran_nut_tram_trong_hon
    thoai_than_effect: tot_de_hoa_giai_tai_hop
```

## Timing Rules (Ứng nghiệm)

### Tiến Thần

| mode | state | timing |
| --- | --- | --- |
| tien_than | vuong_tuong | thua_the_ma_tien_ngay |
| tien_than | huu_tu | doi_thoi_vuong_len_moi_tien |
| tien_than | tuan_khong_or_nguyet_pha | doi_dien_thuc_moi_tien |

### Thoái Thần

| mode | state | timing |
| --- | --- | --- |
| thoai_than | dong_va_bien_deu_vuong | gan_chua_thoai_xa_tat_thoai |
| thoai_than | hao_dong_huu_tu | thoai_ngay |
| thoai_than | mot_trong_hai_hao_vuong | doi_luc_huu_tu_moi_thoai |
| thoai_than | tuan_khong_or_nguyet_pha | doi_dien_thuc_moi_thoai |

```yaml
# TYPE: data | timing_rules
# SECTION: timing_rules
timing_rules:
  - mode: tien_than
    state: vuong_tuong
    timing: thua_the_ma_tien_ngay
  - mode: tien_than
    state: huu_tu
    timing: doi_thoi_vuong_len_moi_tien
  - mode: tien_than
    state: tuan_khong_or_nguyet_pha
    timing: doi_dien_thuc_moi_tien
  - mode: thoai_than
    state: dong_va_bien_deu_vuong
    timing: gan_chua_thoai_xa_tat_thoai
  - mode: thoai_than
    state: hao_dong_huu_tu
    timing: thoai_ngay
  - mode: thoai_than
    state: mot_trong_hai_hao_vuong
    timing: doi_luc_huu_tu_moi_thoai
  - mode: thoai_than
    state: tuan_khong_or_nguyet_pha
    timing: doi_dien_thuc_moi_thoai
```

## Principles

- Tiến/Thoái là xu hướng vận động, không chỉ là nhãn cát/hung tức thời.
- Luôn kết hợp với vượng suy, Nhật/Nguyệt, Tuần không, Nguyệt phá để định thời ứng nghiệm.
- Dụng thần quá yếu thì dù hóa Tiến cũng khó phát lực thực tế.
- **Kị thần dù hóa Thoái, nếu Dụng thần hưu tù cực độ thì vẫn không tốt** — đương lệnh thì không có thoái thực.
- Quy tắc có ngoại lệ theo ngữ cảnh câu hỏi, không áp dụng máy móc.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Tien/Thoai la xu huong van dong, khong chi la nhan cat/hung tuc thoi."
  - id: p2
    rule: "Luon ket hop voi vuong suy, Nhat/Nguyet, Tuan khong, Nguyet pha de dinh thoi ung nghiem."
  - id: p3
    rule: "Dung than qua yeu thi du hoa Tien cung kho phat luc thuc te."
  - id: p4
    rule: "Ky than du hoa Thoai, neu Dung than huu tu cuc do thi van khong tot — duong lenh khong co thoai thuc."
    source: "Nguyen van: 'Dung than qua huu tu, ky than du cho hoa thoai, cung la khong tot, do goi la duoc nhat nguyet sinh phu, duong lenh khong co thoai.'"
  - id: p5
    rule: "Quy tac co ngoai le theo ngu canh cau hoi, khong ap dung may moc."
```

## Glossary

- tien_than: trạng thái hào động hóa theo chiều tăng lực cùng ngũ hành.
- thoai_than: trạng thái hào động hóa theo chiều giảm lực cùng ngũ hành.
- dien_thuc: thời điểm lấp Không/Phá, làm tín hiệu bắt đầu ứng mạnh.

```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: tien_than
    def: "Trang thai hao dong hoa theo chieu tang luc cung ngu hanh."
  - term: thoai_than
    def: "Trang thai hao dong hoa theo chieu giam luc cung ngu hanh."
  - term: dien_thuc
    def: "Thoi diem lap Khong/Pha, lam tin hieu bat dau ung manh."
```