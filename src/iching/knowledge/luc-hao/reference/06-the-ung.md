# Thế Ứng: dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: the_ung_reference_v1
version: "1.0.0"
content_hash: "" # run: sha256sum 06-the-ung.md | cut -c1-16
language: vi
domain: iching
topic: the_ung
status: active
last_updated: 2026-03-16
source_type: summary
source_coverage:
  primary_source: src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_44_64.md
  direct_from_source:
    - tac_dung_cua_the_ung
    - y_nghia_co_ban_the_ung_o_muc_khai_niem_tong_quat
    - y_nghia_luc_than_tri_the_o_muc_tong_hop
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - bang_hoa_va_yaml_hoa_de_parse
    - phan_the_ung_positions_theo_vi_tri_trong_cung
  normalization_note: >
    Ngoai phan tong hop truc tiep tu nguon, file nay co bo sung cau truc schema,
    bang tra cuu va vi tri The/Ung theo cung que de agent de parse hon.
parsing_hint:
  primary_sections:
    - schema
    - core_roles
    - the_ung_positions
    - luc_than_tri_the
    - principles
  preferred_lookup_keys:
    - code
    - name_vi
    - vai_tro
    - luc_than
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - src/iching/knowledge/luc-hao/originals/Lục hào bảo điển - Vương Hổ Ứng_pages_44_64.md
  recommended_chunk_units:
    - core_roles
    - the_ung_positions
    - luc_than_tri_the
  retrieval_aliases:
    - thế ứng
    - thế hào
    - ứng hào
    - trì thế
    - lục thân trì thế
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/04-luc-than.md
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md
    - src/iching/knowledge/luc-hao/reference/03-bat-quai.md
  caution:
    - the_ung_positions_theo_cung_la_phan_normalized_khong_truc_tiep_tu_nguon_nguyen_van
    - khi_luan_the_ung_phai_ket_hop_luc_than_tri_the_moi_ra_duoc_y_nghia_day_du
```

## Source Boundary

- file này giữ ownership cho vai trò cốt lõi của thế/ứng, vị trí thế/ứng theo từng cung, và quy tắc lục thân trì thế.
- chọn dụng thần: xem `07-dung-than.md`; lục thân identity: xem `04-luc-than.md`; hệ thống cung: xem `03-bat-quai.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - the_ung_core_role_definitions
    - the_ung_positions_per_cung
    - luc_than_tri_the_rules
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_selection_rules
    - src/iching/knowledge/luc-hao/reference/04-luc-than.md: luc_than_identity_layer
    - src/iching/knowledge/luc-hao/reference/03-bat-quai.md: cung_system
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: schema
role_fields:
  - code               # the | ung
  - name_vi            # tên tiếng Việt có dấu
  - vai_tro            # vai trò cốt lõi trong quẻ
  - dai_dien           # đối tượng đại diện
  - trang_thai_tot     # điều kiện thuận lợi
  - can_tranh          # điều cần tránh

tri_the_fields:
  - luc_than           # huynh_de | phu_mau | tu_ton | quan_quy | the_tai
  - cat_cho_viec       # các việc hỏi mà trì thế là tốt
  - hung_cho_viec      # các việc hỏi mà trì thế là xấu
  - tam_ly_khi_vuong   # trạng thái khi hào vượng / hữu lực
  - tam_ly_khi_suy     # trạng thái khi suy / bị khắc

position_fields:
  - vi_tri_the         # nhat_the | nhi_the | tam_the | tu_the | ngu_the | du_hon | quy_hon
  - hao_the            # số hào giữ vai trò Thế
  - hao_ung            # số hào đối xứng với Thế
  - ghi_chu            # ý nghĩa kỹ thuật
```

## Core Roles

Trong Lục hào, **Thế** và **Ứng** là hai trục đối xứng quan trọng nhất để xác định:

- **Ta là ai trong quẻ**
- **Đối tượng nào đang đối ứng với ta**
- **Mối quan hệ giữa chủ thể và khách thể**

| code | name_vi | vai_tro | dai_dien | trang_thai_tot | can_tranh |
| --- | --- | --- | --- | --- | --- |
| the | Thế hào | Trung tâm, chủ thể, linh hồn của quẻ, gốc lập trường của quẻ | Bản thân người xem; vận khí; sức khỏe; tâm tính; lập trường; tiêu điểm của sự việc | Được sinh/phù; không bị khắc; không Tuần không; không Nguyệt phá | Bị khắc; suy yếu; lâm không; nguyệt phá |
| ung | Ứng hào | Đối tượng đối ứng với Thế | Đối phương; người yêu; đối thủ; nơi chốn đến; sự kiện; mục tiêu chuyến đi | Ổn định, rõ ràng, có quan hệ phù hợp với nội dung câu hỏi | Quá xung khắc với Thế hoặc biểu hiện đứt gãy quan hệ |

<!-- merged in YAML below -->

## Core Roles (YAML for extraction)

```yaml
# TYPE: data | core_roles
# SECTION: core_roles
the_ung_roles:
  - code: the
    name_vi: Thế hào
    vai_tro: "Trung tâm, chủ thể, linh hồn của quẻ, gốc lập trường của quẻ"
    dai_dien:
      - ban_than_nguoi_xem
      - van_khi
      - suc_khoe
      - tam_tinh
      - lap_truong
      - tieu_diem_su_viec
    trang_thai_tot:
      - duoc_sinh
      - duoc_phu
      - khong_bi_khac
      - khong_tuan_khong
      - khong_nguyet_pha
    can_tranh:
      - bi_khac
      - suy_yeu
      - lam_khong
      - nguyet_pha

  - code: ung
    name_vi: Ứng hào
    vai_tro: "Đối tượng đối ứng với Thế"
    dai_dien:
      - doi_phuong
      - nguoi_yeu
      - doi_thu
      - noi_chon_den
      - su_kien
      - muc_tieu
    trang_thai_tot:
      - on_dinh
      - ro_rang
      - phu_hop_noi_dung_cau_hoi
    can_tranh:
      - xung_dot_qua_manh_voi_the
      - bieu_hien_dut_gay_quan_he
```

## Quy Tắc Diễn Giải Nhanh

- **Thế = ta / người được hỏi chính.**
- **Ứng = người hoặc việc đang đối diện với ta.**
- Nếu hỏi về quan hệ, hợp tác, hôn nhân, kiện tụng, giao dịch: phải đọc **quan hệ giữa Thế và Ứng** trước.
- Nếu Thế mạnh mà Ứng yếu: thường ta chủ động, có ưu thế.
- Nếu Ứng mạnh mà Thế yếu: đối phương/sự việc chi phối ta.
- Nếu Thế và Ứng sinh hợp: dễ có hòa hợp, kết nối, thành sự.
- Nếu Thế và Ứng xung khắc: dễ có mâu thuẫn, cản trở, đứt đoạn.
- Dụng thần khi nằm ngay tại Thế thường không nên bị khắc, cũng không nên lâm Tuần không hay Nguyệt phá.

## Thế Hào / Ứng Hào Trong Cung Quẻ

Vị trí **Thế** không cố định theo số hào tuyệt đối, mà phụ thuộc vào **vị trí của quẻ trong cung**.
Sau khi xác định quẻ thuộc cung nào, mới an được Thế và Ứng.

| vi_tri_the | hao_the | hao_ung | ghi_chu |
| --- | --- | --- | --- |
| nhat_the | hào 1 | hào 4 | quẻ biến hào 1 trong cung |
| nhi_the | hào 2 | hào 5 | quẻ biến hào 2 trong cung |
| tam_the | hào 3 | hào 6 | quẻ biến hào 3 trong cung |
| tu_the | hào 4 | hào 1 | quẻ biến hào 4 trong cung |
| ngu_the | hào 5 | hào 2 | quẻ biến hào 5 trong cung |
| du_hon | hào 4 | hào 1 | quẻ thứ bảy trong cung |
| quy_hon | hào 3 | hào 6 | quẻ cuối cùng trong cung |

> Quy luật đối xứng cơ bản: **1 ↔ 4, 2 ↔ 5, 3 ↔ 6**.

<!-- merged in YAML below -->

## Thế Hào / Ứng Hào (YAML for extraction)

```yaml
# TYPE: data | positions
# SECTION: the_ung_positions
the_ung_positions:
  symmetry_pairs:
    - [1, 4]
    - [2, 5]
    - [3, 6]

  by_cung_position:
    - vi_tri_the: nhat_the
      hao_the: 1
      hao_ung: 4
      ghi_chu: "Quẻ vị trí thứ 2 trong cung"
    - vi_tri_the: nhi_the
      hao_the: 2
      hao_ung: 5
      ghi_chu: "Quẻ vị trí thứ 3 trong cung"
    - vi_tri_the: tam_the
      hao_the: 3
      hao_ung: 6
      ghi_chu: "Quẻ vị trí thứ 4 trong cung"
    - vi_tri_the: tu_the
      hao_the: 4
      hao_ung: 1
      ghi_chu: "Quẻ vị trí thứ 5 trong cung"
    - vi_tri_the: ngu_the
      hao_the: 5
      hao_ung: 2
      ghi_chu: "Quẻ vị trí thứ 6 trong cung"
    - vi_tri_the: du_hon
      hao_the: 4
      hao_ung: 1
      ghi_chu: "Quẻ vị trí thứ 7 trong cung"
    - vi_tri_the: quy_hon
      hao_the: 3
      hao_ung: 6
      ghi_chu: "Quẻ vị trí thứ 8 trong cung"
```

## Lục Thân Trì Thế

> "Trì thế" = Lục Thân nằm ngay tại vị trí hào Thế.  
> Ý nghĩa cát/hung phải xét theo **nội dung câu hỏi**, không được đánh giá tuyệt đối.

| luc_than | cat_cho_viec | hung_cho_viec |
| --- | --- | --- |
| tu_ton | Mua bán; xuất hành; giải tỏa phiền não; đi công tác | Học tập; thi cử; cầu quan; hôn nhân nữ; bệnh của chồng |
| huynh_de | Mua nhà; nhận thưởng; văn thư giấy tờ; chờ tin tức | Mua bán; tài vận; hôn nhân nam; tai nạn |
| phu_mau | Thi cử; thư tín; văn thư; ký kết khế ước/hợp đồng | Bệnh tật của con cái; chuyện sinh dục |
| the_tai | Mua bán; tài vận; hôn nhân nam; tìm vật mất | Việc liên quan bố mẹ/trưởng bối; mua nhà đất |
| quan_quy | Cầu quan; thăng chức; điều chuyển công việc; hôn nhân nữ; thi cử | Bệnh tật của bản thân; an nguy anh em |

## Lục Thân Trì Thế Theo Trạng Thái

| luc_than | tam_ly_khi_vuong | tam_ly_khi_suy |
| --- | --- | --- |
| tu_ton | Vô tư; ít bệnh; vui vẻ; khoái hoạt | Phiền muộn; sa sút cảm xúc; mặt ủ mày chau |
| huynh_de | Có nghĩa khí; bạn bè đông; giúp đỡ lẫn nhau | Rủi ro; tốn tiền; kém duyên với phái nữ |
| phu_mau | Dễ có tin vui; được thưởng; tài lộc theo đuổi | Lao lực; vất vả; tâm tình phiền muộn |
| the_tai | Tài vận hanh thông; mọi việc trôi chảy | Khế ước khó thành; duyên với cha mẹ mỏng |
| quan_quy | Có chức quyền; nổi danh; tiền đồ sáng | Tật bệnh; buồn rầu; dễ gặp tai nạn |

<!-- merged in YAML below -->

## Lục Thân Trì Thế (YAML for extraction)

```yaml
# TYPE: data | luc_than_rules
# SECTION: luc_than_tri_the
luc_than_tri_the:
  - luc_than: tu_ton
    cat_cho_viec: [mua_ban, xuat_hanh, giai_toa_phien_nao, di_cong_tac]
    hung_cho_viec: [hoc_tap, thi_cu, cau_quan, hon_nhan_nu, benh_cua_chong]
    tam_ly_khi_vuong: [vo_tu, it_benh, vui_ve, khoai_hoat]
    tam_ly_khi_suy: [phien_muon, sa_sut_cam_xuc, mat_u_may_chau]

  - luc_than: huynh_de
    cat_cho_viec: [mua_nha, nhan_thuong, van_thu_giay_to, cho_tin_tuc]
    hung_cho_viec: [mua_ban, tai_van, hon_nhan_nam, tai_nan]
    tam_ly_khi_vuong: [co_nghia_khi, ban_be_dong, giup_do_lan_nhau]
    tam_ly_khi_suy: [rui_ro, ton_tien, kem_duyen_phai_nu]

  - luc_than: phu_mau
    cat_cho_viec: [thi_cu, thu_tin, van_thu, ky_ket_hop_dong]
    hung_cho_viec: [benh_tat_con_cai, chuyen_sinh_duc]
    tam_ly_khi_vuong: [co_tin_vui, duoc_thuong, tai_loc_theo_duoi]
    tam_ly_khi_suy: [lao_luc, vat_va, phien_muon]

  - luc_than: the_tai
    cat_cho_viec: [mua_ban, tai_van, hon_nhan_nam, tim_vat_mat]
    hung_cho_viec: [viec_lien_quan_truong_boi, mua_nha_dat]
    tam_ly_khi_vuong: [tai_van_hanh_thong, moi_viec_troi_chay]
    tam_ly_khi_suy: [khe_uoc_kho_thanh, duyen_cha_me_mong]

  - luc_than: quan_quy
    cat_cho_viec: [cau_quan, thang_chuc, dieu_chuyen_cong_viec, hon_nhan_nu, thi_cu]
    hung_cho_viec: [benh_tat_ban_than, an_nguy_anh_em]
    tam_ly_khi_vuong: [co_chuc_quyen, noi_danh, tien_do_sang]
    tam_ly_khi_suy: [tat_benh, buon_rau, de_gap_tai_nan]
```

## Principles

- Thế là điểm neo đầu tiên khi luận quẻ: chưa xác định rõ Thế thì chưa nên luận sâu.
- Muốn an đúng Thế/Ứng phải biết quẻ đang ở vị trí nào trong **bản cung**; xem thêm `bat-quai.md`.
- Ứng không nhất thiết là "người đối đầu"; đó là bất kỳ đối tượng nào đang đứng ở phía đối ứng với Thế.
- Không phán cát hung của "Lục Thân trì thế" theo kiểu tuyệt đối; phải gắn với câu hỏi cụ thể.
- Khi Dụng thần trùng với Thế, cần ưu tiên kiểm tra trạng thái bị khắc, Tuần không, Nguyệt phá.
- Khi luận chuẩn, cần kết hợp thêm:
  - Nhật thần và Nguyệt lệnh
  - Hào động hay tĩnh
  - Quan hệ sinh khắc giữa các hào
  - Lục Thần để biết tính chất phụ trợ
- Ghi nhớ nguyên tắc thực hành: **Thế là bản thân, Ứng là đối tượng đối ứng**.
- Dụng thần có thể biến thiên theo Lục Thân, nhưng trục Thế/Ứng vẫn là điểm neo đầu tiên khi đọc quẻ.

## Principles (YAML for extraction)

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    text: "Thế là điểm neo đầu tiên khi luận quẻ: chưa xác định rõ Thế thì chưa nên luận sâu."
  - id: p2
    text: "Muốn an đúng Thế/Ứng phải biết quẻ đang ở vị trí nào trong bản cung."
    see_also: bat-quai.md
  - id: p3
    text: "Ứng không nhất thiết là đối đầu; đó là bất kỳ đối tượng nào đứng ở phía đối ứng với Thế."
  - id: p4
    text: "Không phán cát hung của Lục Thân trì thế theo kiểu tuyệt đối; phải gắn với câu hỏi cụ thể."
  - id: p5
    text: "Khi Dụng thần trùng với Thế, cần ưu tiên kiểm tra trạng thái bị khắc, Tuần không, Nguyệt phá."
  - id: p6
    text: "Khi luận chuẩn cần kết hợp Nhật thần, Nguyệt lệnh, Hào động/tĩnh, sinh khắc giữa hào, và Lục Thần."
    requires:
      - nhat_than
      - nguyet_lenh
      - hao_dong_tinh
      - quan_he_sinh_khac
      - luc_than
  - id: p7
    text: "Thế là bản thân, Ứng là đối tượng đối ứng."
    tag: core_rule
  - id: p8
    text: "Dung than co the bien thien theo Luc Than, nhung truc The/Ung van la diem neo dau tien khi doc que."
```

## Glossary

- the_hao: Hào đại diện cho bản thân hoặc chủ thể được hỏi.
- ung_hao: Hào đại diện cho đối tượng, người kia, hoặc sự việc phía đối ứng.
- tri_the: Một Lục Thân nằm tại vị trí hào Thế.
- hao_the: Hào mang vai trò chủ thể trong quẻ.
- hao_ung: Hào đối xứng với hào Thế, đại diện khách thể/đối tượng.
- tuan_khong: Trạng thái rỗng/không lực theo tuần giáp.
- nguyet_pha: Trạng thái bị chi tháng xung phá, làm suy yếu đáng kể.
- nhat_than: Địa chi của ngày bói, tác động trực tiếp lên hào.
- nguyet_lenh: Địa chi của tháng bói, nguồn sinh vượng quan trọng nhất.
- linh_hon_cua_que: Cách gọi nhấn mạnh vai trò trung tâm của Thế hào trong toàn quẻ.

## Glossary (YAML for extraction)

```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: the_hao
    def: "Hào đại diện cho bản thân hoặc chủ thể được hỏi."
  - term: ung_hao
    def: "Hào đại diện cho đối tượng, người kia, hoặc sự việc phía đối ứng."
  - term: tri_the
    def: "Một Lục Thân nằm tại vị trí hào Thế."
  - term: hao_the
    def: "Hào mang vai trò chủ thể trong quẻ."
  - term: hao_ung
    def: "Hào đối xứng với hào Thế, đại diện khách thể/đối tượng."
  - term: tuan_khong
    def: "Trạng thái rỗng/không lực theo tuần giáp."
  - term: nguyet_pha
    def: "Trạng thái bị chi tháng xung phá, làm suy yếu đáng kể."
  - term: nhat_than
    def: "Địa chi của ngày bói, tác động trực tiếp lên hào."
  - term: nguyet_lenh
    def: "Địa chi của tháng bói, nguồn sinh vượng quan trọng nhất."
  - term: linh_hon_cua_que
    def: "Cach goi nhan manh vai tro trung tam cua The hao trong toan que."
```
