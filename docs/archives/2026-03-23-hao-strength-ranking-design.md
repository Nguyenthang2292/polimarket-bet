# Hào Strength Ranking System — Design Specification

**Date:** 2026-03-23
**Status:** Validated
**Author:** Brainstorming session

---

## 1. Tóm Tắt

Hệ thống tính điểm lực lượng (strength score) cho từng hào trong quẻ Lục hào.
Output phục vụ agent tiêu thụ — không phải con người — dùng đồng thời cho:

- Đánh giá tổng lực Dụng thần (cát/hung)
- So sánh tương quan Dụng thần vs Kị thần
- Đoán ứng kỳ (timing)
- Đầu vào trung gian cho pipeline luận quẻ

---

## 2. Kiến Trúc Tổng Quan

```
Gate Check → Base Score (nguyệt kiến) → L2 Modifiers (absolute) → L3 Modifiers (nội quẻ) → Final Score
```

**Output per hào:**

```json
{
  "hao_id": "hao_3",
  "inert": false,
  "base": 8,
  "l2_delta": 3,
  "l3_delta": -3,
  "final_score": 8,
  "modifier_flags": ["dong", "tien_than", "ky_than_active"],
  "timing_signals": ["tien_than", "xuat_khong_pending"]
}
```

**Score range:** `[0, 15]` (clamp sau mỗi layer)
- `0` = nguyệt phá, còn sống (≠ inert)
- `15` = cực vượng
- `inert: true` → `score: null`

---

## 3. Assumptions

| ID | Assumption |
|---|---|
| A1 | Nguyệt kiến có trọng số cao nhất — "đọc nguyệt trước" là nguyên tắc cứng |
| A2 | Hào động có quyền tác động lên hào tĩnh, không đảo chiều |
| A3 | Không vong hưu tù bất động = near-inert, không phải tuyệt đối |
| A4 | Hào vị (vị trí 1–6) và Lục thần (6 gods) là lớp tượng, không tham gia score |
| A5 | Phản ngâm, phục ngâm là signal bổ sung ở L3, không phải gate |
| A6 | Phi/Phục chỉ áp dụng khi Dụng thần không xuất hiện trong quẻ chủ |

---

## 4. Non-Goals

- Không tính ý nghĩa tượng (body part, phong thủy, nhân vật)
- Không quyết định cát/hung — chỉ cung cấp score; agent khác kết luận
- Không xử lý chọn Dụng thần (thuộc `07-dung-than.md`)

---

## 5. Computation Order (bắt buộc tuần tự)

```
1. Tính base_score cho TẤT CẢ hào (nguyệt kiến)
2. Gate check từng hào → đánh dấu inert
3. Tính l2_delta từng hào độc lập
4. l2_score = base + l2_delta (clamp [0,15])
5. Layer 3: dùng l2_score của source → tính l3_delta cho target
6. final_score = clamp(l2_score + l3_delta, 0, 15)
7. Tổng hợp modifier_flags + timing_signals
```

> **Quan trọng:** Step 4 phải hoàn chỉnh trước step 5. L3 cần `l2_score` đã ổn định để kiểm tra `source l2_score ≥ 2`.

---

## 6. Gate Layer

Một hào bị đánh dấu `inert: true` khi **tất cả** điều kiện sau đồng thời đúng:

```yaml
gate_conditions:
  - hao_trang_thai: huu_tu         # nguyệt khắc hoặc hành suy theo tháng
  - dong_tinh: tinh                # không phát động, không ám động
  - khong_vong: tuan_khong_active  # đang trong tuần không
  - ngoai_luc: none                # không có nhật sinh, không có hào động sinh
```

Output khi inert:
```json
{ "inert": true, "reason": ["huu_tu", "tuan_khong", "bat_dong", "no_external_support"], "score": null }
```

---

## 7. Base Score — Nguyệt Kiến

| Trạng thái nguyệt | base_score | ghi chú |
|---|---|---|
| `lam_nguyet` (tỷ hòa cùng chi tháng) | 10 | cực vượng |
| `vuong` (nguyệt sinh hào) | 8 | |
| `tuong` (hành vượng theo mùa) | 6 | |
| `nguyet_hop` (nguyệt hợp vào hào) | 5 | tăng lực nhưng bị "trói" |
| `huu` (hành bình) | 3 | |
| `tu` (nguyệt khắc hào) | 1 | còn lực nhỏ |
| `nguyet_pha` (nguyệt phá hào) | 0 | mất nền, modifier vẫn có thể cứu |

> `base = 0` (nguyệt phá) ≠ inert. Hào vẫn active nếu còn động hoặc được nhật/hào sinh.

---

## 8. Layer 2 — Absolute Modifiers

Áp dụng độc lập cho từng hào, không phụ thuộc hào khác.

### 8A. Nhật Thần

| Action | Điều kiện | delta | flag |
|---|---|---|---|
| `nhat_sinh` | nhật sinh hào | +2 | — |
| `nhat_ty_hoa` | nhật cùng chi với hào | +2 | — |
| `nhat_khac_huu_tu` | nhật khắc hào đang hưu/tù | -3 | — |
| `am_dong` | hào tĩnh vượng + thỏa 1/5 đk + nhật xung | +3 | `am_dong` |
| `nhat_pha` | hào hưu/tù + nguyệt khắc trước + nhật xung | -4 | `nhat_pha` |
| `xung_thuc` | tuần không + nhật xung | +2 | `xung_thuc` |
| `hop_tru` | đang xung + nhật hợp | -1 | `hop_tru` |
| `xung_khai` | đang hợp + nhật xung | +1 | `xung_khai` |

### 8B. 12 Trạng Thái Sinh Diệt

Chỉ 4 trạng thái `cat_hung_weight: cao` tham gia score. Còn lại chỉ ghi flag tượng.

| Stage | Điều kiện | delta | flag |
|---|---|---|---|
| `truong_sinh` | tại nhật hoặc nguyệt | +2 | `truong_sinh` |
| `de_vuong` | tại nhật hoặc nguyệt | +2 | `de_vuong` |
| `mo` (nhập khố) | hưu/tù không phá | -3 | `nhap_mo_hung` |
| `mo` (nhập khố) | vượng/tướng | 0 | `nhap_mo_neutral` |
| `tuyet` | vô khí | -3 | `tuyet_hung` |
| `tu_dia` | phát động đơn độc | -3 | `tu_dia` |

### 8C. Không Vong

| Điều kiện | delta | flag |
|---|---|---|
| Tuần không + hưu/tù + bất động | → Gate (inert) | — |
| Tuần không + vượng/tướng | -1 | `tuan_khong_vuong` |
| Tuần không + phát động | 0 | `tuan_khong_dong` |
| Xuất không | +1 | `xuat_khong_pending` |

### 8D. Động / Tĩnh / Biến Hào

| Trạng thái | delta | flag |
|---|---|---|
| `hao_dong` (phát động) | +2 | `dong` |
| `am_dong` | (đã tính 8A) | — |
| `hao_tinh` | 0 | — |
| `hoi_dau_sinh` | +2 | `hoi_dau_sinh` |
| `hoi_dau_khac` | -3 | `hoi_dau_khac` |
| `tien_than` vượng | +1 | `tien_than` |
| `thoai_than` hưu | -2 | `thoai_than` |
| `phan_ngam` (biến xung) | -2 | `phan_ngam` |
| `phuc_ngam` (biến ra chính nó) | -1 | `phuc_ngam` |

---

## 9. Layer 3 — Relative Modifiers (Nội Quẻ)

**Điều kiện chạy L3:** source hào phải có `l2_score ≥ 2` (không inert, không vô lực).

### 9A. Tam Giác Lực: Nguyên Thần / Kị Thần / Cừu Thần

Áp dụng lên hào target từ source trong quẻ:

| Quan hệ | Điều kiện source | delta lên target |
|---|---|---|
| `nguyen_than` sinh target | `l2_score ≥ 2` + không bị `hop_tru` | +2 |
| `nguyen_than` sinh target | bị `hop_tru` | +0, flag: `nguyen_than_bi_hop` |
| `nguyen_than` + `dong_hoa_hoi_dau_sinh` | động + hồi đầu sinh | +3 |
| `ky_than` khắc target | `l2_score ≥ 2` + phát động | -3 |
| `ky_than` khắc target | hưu/tù tĩnh | -1 |
| `cuu_than` sinh kị thần | `l2_score ≥ 2` | -1 (gián tiếp qua kị) |
| `cuu_than` khắc nguyên thần | active | -1 (mất nguồn sinh) |

### 9B. Phi Thần / Phục Thần

Chỉ áp dụng khi `dung_than_is_hidden: true`:

| Quan hệ phi-phục | delta lên phục thần |
|---|---|
| `phi_sinh_phuc` | -1 (tiết khí phục) |
| `phuc_khac_phi` | +2 (phá thế che) |
| `phuc_sinh_phi` | -2 (phục bị tiết) |
| `phi_khac_phuc` | -3 |
| phi hưu/tù hoặc bị xung/phá | +1 (giảm áp chế) |

### 9C. Lục Hợp / Lục Xung / Tam Hợp Cục / Tam Hình

| Pattern | Điều kiện | delta | flag |
|---|---|---|---|
| `hao_hop_hao` | cả hai hào active | +1 mỗi hào | `hao_hop` |
| `dong_gap_hop` | target là hào động bị hào khác hợp | -2 | `dong_bi_hop` |
| `luc_xung_noi` | hai hào trong quẻ xung nhau | ±1 tùy Dụng/Kị | `luc_xung_noi` |
| `tam_hop_cuc_thanh` | đủ 3 chi trong quẻ tạo cục | +3 | `tam_hop_cuc` |
| `tam_hinh` | hào nằm trong thế hình | -1 | `tam_hinh` |
| `phan_ngam_len_dung_than` | biến hào xung Dụng thần | -2 thêm | `phan_ngam_critical` |

---

## 10. Edge Cases

| Case | Xử lý |
|---|---|
| Nguyệt phá (`base=0`) + hào động | Không inert. Tiếp tục tính — động đẩy score lên từ nền 0 |
| Tuần không + vượng + tam hợp cục | Không inert. `-1 + 3 = +2` net |
| Nguyên thần bị hợp trú | Flag `nguyen_than_bi_hop`, delta=0 — chờ xung khai |
| Kị thần hưu tù tĩnh | delta=-1 (không phải -3) — áp lực nhẹ |
| Phục thần (`dung_than_is_hidden`) | Chạy phi/phục rules thay thế tam giác lực |
| `hoi_dau_khac` lên Dụng thần | -3 từ biến hào + kị thần nếu có — chỉ cap ở final |
| Ám động Nguyên thần | Flag `am_dong` + delta +3 ở L2, L3 tính sinh Dụng bình thường |
| Quẻ tĩnh (không hào động) | Bỏ mọi `dong` modifier. L3 so sánh vượng/suy thuần túy |

---

## 11. timing_signals

Subset của `modifier_flags` dùng riêng cho agent ứng kỳ — không cần parse toàn bộ context:

```yaml
timing_signal_sources:
  - tien_than         # xu hướng tiến → ứng khi vuong
  - thoai_than        # xu hướng lui → ứng khi huu_tu
  - xuat_khong_pending  # chờ ra khỏi tuần
  - xung_thuc         # thực không → mốc ứng
  - nguyet_pha        # chờ thực phá hoặc hợp phá
  - hop_tru           # chờ xung khai
  - am_dong           # ngầm hoạt động, ứng khi đủ điều kiện
  - nhat_pha          # mốc ứng gần
  - phan_ngam         # ứng kỳ vòng vèo, lặp lại
```

---

## 12. Decision Log

| Quyết định | Alternatives | Lý do chọn |
|---|---|---|
| Approach B (hierarchical) | A (flat sum), C (multiplicative) | Trung thành thứ bậc nguyệt→nhật→nội quẻ của corpus |
| Output hybrid (score + inert flag) | Pure score | Agent cần phân biệt "hào chết" vs "hào yếu" |
| Gate = tất cả điều kiện đồng thời | Bất kỳ một điều kiện | Corpus: "không vong không tuyệt đối vô hiệu" |
| Hào vị không tham gia score | Có tham gia | Hào vị là lớp tượng, không phải lực lượng |
| `timing_signals` là field riêng | Parse từ modifier_flags | Agent ứng kỳ không cần full context |
| clamp `[0, 15]` | `[-10, +10]` | Score âm gây nhầm với inert; 0 = nguyệt phá alive |
| L3 chỉ tác động khi source `l2_score ≥ 2` | Mọi source đều tác động | Nguyên thần hưu tù không sinh được — cứng từ nguồn |
| Computation tuần tự 7 bước | Song song | L3 phụ thuộc l2_score đã hoàn chỉnh của tất cả hào |

---

## 13. Source References

| File | Vai trò trong design |
|---|---|
| `13-suy-vuong-cua-hao.md` | Base score + nguyệt kiến rules |
| `14-nhat-than.md` | L2 nhật thần modifiers |
| `15-khong-vong.md` | L2 không vong modifiers |
| `16-thap-nhi-trang-thai-sinh-diet.md` | L2 12 trạng thái modifiers |
| `17-sinh-khac-hao-dong-tinh.md` | L2 động/tĩnh/biến hào modifiers |
| `09-tien-thoai.md` | L2 tiến/thoái thần modifiers |
| `10-nguyen-than.md` | L3 nguyên thần rules |
| `11-ky-than.md` | L3 kị thần rules |
| `12-cuu-than.md` | L3 cừu thần rules |
| `08-phi-phuc.md` | L3 phi/phục rules |
| `18-luc-hop.md` | L3 lục hợp modifiers |
| `19-tam-hop-cuc.md` | L3 tam hợp cục modifiers |
| `20-luc-xung.md` | L3 lục xung modifiers |
| `21-tam-hinh.md` | L3 tam hình modifiers |
| `22-phan-ngam-phuc-ngam.md` | L2/L3 phản ngâm/phục ngâm signals |
