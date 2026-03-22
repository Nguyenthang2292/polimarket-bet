# Lục Thần (6-gods): dữ liệu chuẩn hóa cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: luc_than_6gods_reference_v1
version: "1.0.0"
content_hash: "" # sha256sum 05-luc-than-6-gods.md | cut -c1-16
language: vi
domain: iching
topic: luc_than_6gods
status: active
last_updated: 2026-03-16
source_type: summary
source_coverage:
  primary_source: general_iching_foundation
  direct_from_source:
    - luc_than_6gods_definitions
    - assignment_rules_by_day_stem
    - quality_characteristics_per_god
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - yaml_hoa_de_parse
note: >
  Lục Thần (六神) hay Lục Thú = Sáu vị thần — PHÂN BIỆT với Lục Thân (六親)
  ở file luc-than.md. Hậu tố "-6-gods" trong tên file để tránh nhầm lẫn khi
  dịch sang tiếng Anh (cả hai đều phiên âm thành "luc than").
  Lục Thần KHÔNG quyết định cát hung — chỉ xác định TÍNH CHẤT và NGUYÊN NHÂN
  của sự việc. Kết hợp Lục Thân (chuyện gì) + Lục Thần (tính chất thế nào).
parsing_hint:
  primary_sections:
    - schema
    - assignment_rules
    - elements
    - principles
  preferred_lookup_keys:
    - code
    - name_vi
    - ngu_hanh
    - thien_can_ngay
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - general_iching_foundation
  recommended_chunk_units:
    - assignment_rules
    - elements
  retrieval_aliases:
    - lục thần
    - sáu thần
    - thanh long bạch hổ chu tước câu trần đằng xà huyền vũ
    - six gods
    - six spirits
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/04-luc-than.md
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md
  caution:
    - luc_than_6gods_khong_quyet_dinh_cat_hung_chi_xac_dinh_tinh_chat_nguyen_nhan
    - ket_hop_04_luc_than_de_biet_chuyen_gi_xay_ra_ket_hop_5_de_biet_tinh_chat_the_nao
```

## Source Boundary

- file này giữ ownership cho định nghĩa lục thần (6 gods), quy tắc gán theo ngày bốc, và tính chất của từng thần.
- lục thần KHÔNG quyết định cát hung — chỉ xác định tính chất và nguyên nhân.
- lớp quan hệ (đối tượng): xem `04-luc-than.md`; chọn dụng thần: xem `07-dung-than.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - luc_than_6gods_definitions
    - assignment_by_day_stem
    - quality_characteristics_per_god
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/04-luc-than.md: relation_identity_layer
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_selection_context
```

## Schema

<!-- merged in YAML below -->
```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
element_fields:
  - code          # mã định danh ASCII không dấu
  - name_vi       # tên tiếng Việt có dấu
  - ten_tat       # tên viết tắt (Xà, Vũ, v.v.)
  - ngu_hanh      # ngũ hành của thần (ít dùng để sinh khắc)
  - phuong_vi     # phương vị không gian
  - dac_diem      # đặc điểm cốt lõi
  - con_nguoi     # tính cách con người mang thần này
  - su_vat        # sự vật, hiện tượng liên quan
  - benh_tat      # bệnh tật liên quan

assignment_rule_fields:
  - thien_can_ngay  # Thiên can của ngày bói
  - than_khoi_hao_1 # Lục Thần bắt đầu tại Sơ hào (hào 1)
  - thu_tu          # thứ tự xoay vòng từ hào 1 lên hào 6
```

## Assignment Rules (Quy tắc an Lục Thần)

Xác định dựa vào **Thiên can của ngày bói**. Thứ tự cố định từ Sơ hào (1) lên Thượng hào (6):

> **Thanh Long → Chu Tước → Câu Trần → Đằng Xà → Bạch Hổ → Huyền Vũ**

| thien_can_ngay | than_khoi_hao_1 |
| --- | --- |
| Giáp, Ất (Mộc) | **Thanh Long** |
| Bính, Đinh (Hỏa) | **Chu Tước** |
| Mậu (Thổ dương) | **Câu Trần** |
| Kỷ (Thổ âm) | **Đằng Xà** |
| Canh, Tân (Kim) | **Bạch Hổ** |
| Nhâm, Quý (Thủy) | **Huyền Vũ** |

### Bảng đầy đủ theo từng ngày (hào 1 → hào 6)

| Hào | Giáp/Ất | Bính/Đinh | Mậu | Kỷ | Canh/Tân | Nhâm/Quý |
| --- | --- | --- | --- | --- | --- | --- |
| **6** | Huyền Vũ | Thanh Long | Chu Tước | Câu Trần | Đằng Xà | Bạch Hổ |
| **5** | Bạch Hổ | Huyền Vũ | Thanh Long | Chu Tước | Câu Trần | Đằng Xà |
| **4** | Đằng Xà | Bạch Hổ | Huyền Vũ | Thanh Long | Chu Tước | Câu Trần |
| **3** | Câu Trần | Đằng Xà | Bạch Hổ | Huyền Vũ | Thanh Long | Chu Tước |
| **2** | Chu Tước | Câu Trần | Đằng Xà | Bạch Hổ | Huyền Vũ | Thanh Long |
| **1** | **Thanh Long** | **Chu Tước** | **Câu Trần** | **Đằng Xà** | **Bạch Hổ** | **Huyền Vũ** |

<!-- merged in YAML below -->
```yaml
# TYPE: data | assignment_rules
# SECTION: luc_than_6gods_assignment
assignment_rules:
  sequence: [thanh_long, chu_tuoc, cau_tran, dang_xa, bach_ho, huyen_vu]
  by_thien_can:
    - thien_can: [giap, at]
      ngu_hanh: moc
      khoi_hao_1: thanh_long
    - thien_can: [binh, dinh]
      ngu_hanh: hoa
      khoi_hao_1: chu_tuoc
    - thien_can: [mau]
      ngu_hanh: tho
      khoi_hao_1: cau_tran
    - thien_can: [ky]
      ngu_hanh: tho
      khoi_hao_1: dang_xa
    - thien_can: [canh, tan]
      ngu_hanh: kim
      khoi_hao_1: bach_ho
    - thien_can: [nham, quy]
      ngu_hanh: thuy
      khoi_hao_1: huyen_vu
```

## Elements

| code | name_vi | ten_tat | ngu_hanh | phuong_vi | dac_diem | con_nguoi | su_vat | benh_tat |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **thanh_long** | Thanh Long | Long | moc | trai | Cao quý & Cát tường | Xuất thân danh môn, cao quý, giàu có, hiền lành, thanh cao, đoan trang, thông minh, có lễ phép, háo sắc | Tiền tài, cát tường, may mắn, vui sướng, tiệc rượu, yến hội, ẩm thực, đi thăm bạn, nhân nghĩa, hoa lệ, xinh đẹp, cách ăn mặc, hòa thuận, mềm lòng, mỹ lệ, trang trí, sinh dục, sắc tình | Đau nhức, ngứa |
| **chu_tuoc** | Chu Tước | Tước | hoa | truoc | Khéo léo & Thị phi | Nói nhiều, líu lo không ngừng, mỉm cười, xảo biện, hay cãi lộn, tức giận, phẫn nộ, nghề liên quan ngôn từ | Ấn tín, văn thư, văn chương, công hàm, giấy khen, văn kiện, ngôn từ, điện tín, văn tự, thư tịch, tin tức, ca hát, kiện tụng, nguyền rủa, thị phi, hỏa hoạn, nến, ồn ào, rên rỉ, học tập, giáo dục | Chứng viêm |
| **cau_tran** | Câu Trần | Trần | tho | giua | Trì trệ & Chính trực | Công chức, trung thực nhưng ngu dốt, trì độn, cứng nhắc, liên lụy, lo lắng liên tục, chưa quen thuộc | Quan tụng, công an, nha môn, lao ngục, cơ quan chính phủ, văn phòng, ruộng đồng, bất động sản, đất đai, kiến trúc, cây nông nghiệp, trong phòng, nhà tù, kiện tụng | Sưng vù, ngã nhào, ung thư |
| **dang_xa** | Đằng Xà | Xà | tho | mat_trai | Quái dị & Dối trá | Tham lam, nghi kỵ, keo kiệt, dài dòng, khó chịu, dối trá, tiểu nhân ám toán, khó đối phó, tâm trí loạn lạc, hoảng sợ | Chuyện kỳ dị, giật mình, ngoài ý muốn, âm tà, kiện cáo, phiền phức, triền miên nan giải, bắt lấy không thả, phụ thuộc, cồng kềnh, dây thừng, dài nhỏ quăn xoắn, sự việc phức tạp, bị bắt giữ | Lo sợ, ác mộng |
| **bach_ho** | Bạch Hổ | Hổ | kim | phai | Hung hãn & Uy quyền | Quả quyết, hung mãnh, lòng dạ ác động, oán cừu, hào sảng, uy vũ, có quyền lực | Tai nạn, bị thương, thương vong, máu me, huyết quang, tang sự, sắp sinh, sinh dục, đao kiếm, hình phòng, phẫu thuật, đánh nhau, đường xá, tai nạn xe cộ, y dược | Gãy xương, bệnh tai |
| **huyen_vu** | Huyền Vũ | Vũ | thuy | sau | Ám muội & Gian trá | Âm thầm, ám muội, gian trá, trộm cắp, âm mưu, giảo hoạt, ăn ý, lừa đảo, kẻ cờ bạc, khó mở miệng, xấu hổ | Việc ngầm, lừa gạt, thất thoát tài sản, bất tri bất giác, nhà vệ sinh, dơ bẩn, kế thừa, màu đen, tà khí, phong thấp, ẩm ướt, phiền muộn, dâm tà, dâm loạn, nội tâm | Bệnh ẩn, phong thấp, độc tố |

<!-- merged in YAML below -->
## Elements (YAML for extraction)

```yaml
# TYPE: data | core_elements
# SECTION: luc_than_6gods_data
luc_than_6gods:
  - code: thanh_long
    name_vi: Thanh Long
    ten_tat: Long
    ngu_hanh: moc
    phuong_vi: trai
    dac_diem: "Cao quý & Cát tường"
    con_nguoi: [danh_mon, cao_quy, giau_co, hien_lanh, thanh_cao, doan_trang, thong_minh, le_phep, hao_sac]
    su_vat: [tien_tai, cat_tuong, may_man, vui_suong, tiec_ruou, yen_hoi, am_thuc, tham_ban, nhan_nghia, hoa_le, xinh_dep, cach_an_mac, hoa_thuan, mem_long, my_le, trang_tri, sinh_duc, sac_tinh]
    benh_tat: [dau_nhuc, ngua]

  - code: chu_tuoc
    name_vi: Chu Tước
    ten_tat: Tước
    ngu_hanh: hoa
    phuong_vi: truoc
    dac_diem: "Khéo léo & Thị phi"
    con_nguoi: [noi_nhieu, liu_lo_khong_ngung, mim_cuoi, xao_bien, hay_cai_lon, tuc_gian, phan_no, nghe_ngon_tu]
    su_vat: [an_tin, van_thu, van_chuong, cong_ham, giay_khen, van_kien, ngon_tu, dien_tin, van_tu, thu_tich, tin_tuc, ca_hat, kien_tung, nguyen_rua, thi_phi, hoa_hoan, nen, on_ao, tap_am, ren_ri, hoc_tap, giao_duc]
    benh_tat: [chung_viem]

  - code: cau_tran
    name_vi: Câu Trần
    ten_tat: Trần
    ngu_hanh: tho
    phuong_vi: giua
    dac_diem: "Trì trệ & Chính trực"
    con_nguoi: [cong_chuc, trung_thuc, ngu_dot, tri_don, cung_nhac, lien_luy, lo_lang, chua_quen_thuoc]
    su_vat: [quan_tung, cong_an, nha_mon, lao_nguc, co_quan_chinh_phu, van_phong, ruong_dong, bat_dong_san, dat_dai, kien_truc, cay_nong_nghiep, trong_phong, nha_tu, kien_tung]
    benh_tat: [sung_vu, nga_nhao, ung_thu]

  - code: dang_xa
    name_vi: Đằng Xà
    ten_tat: Xà
    ngu_hanh: tho
    phuong_vi: mat_trai
    dac_diem: "Quái dị & Dối trá"
    con_nguoi: [tham_lam, nghi_ky, keo_kiet, dai_dong, kho_chiu, doi_tra, tieu_nhan, kho_doi_pho, tam_tri_loan_lac, hoang_so]
    su_vat: [chuyen_ky_di, giat_minh, ngoai_y_muon, am_ta, kien_cao, phien_phuc, triem_mien_nan_giai, bat_lay_khong_tha, phu_thuoc, cong_kenh, day_thua, dai_nho_quan_xoan, viec_phuc_tap, bi_bat_giu]
    benh_tat: [lo_so, ac_mong]

  - code: bach_ho
    name_vi: Bạch Hổ
    ten_tat: Hổ
    ngu_hanh: kim
    phuong_vi: phai
    dac_diem: "Hung hãn & Uy quyền"
    con_nguoi: [qua_quyet, hung_manh, long_da_ac_dong, oan_cuu, doc_ac, hao_sang, uy_vu, co_quyen_luc]
    su_vat: [tai_nan, bi_thuong, thuong_vong, mau_me, huyet_quang, tang_su, sap_sinh, sinh_duc, dao_kiem, hinh_phong, phau_thuat, danh_nhau, duong_xa, tai_nan_xe_co, y_duoc]
    benh_tat: [gay_xuong, benh_tai]

  - code: huyen_vu
    name_vi: Huyền Vũ
    ten_tat: Vũ
    ngu_hanh: thuy
    phuong_vi: sau
    dac_diem: "Ám muội & Gian trá"
    con_nguoi: [am_tham, am_muoi, gian_tra, trom_cap, am_muu, giao_hoat, an_y, lua_dao, co_bac, kho_mo_mieng, xau_ho]
    su_vat: [viec_ngam, lua_gat, that_thoat_tai_san, bat_tri_bat_giac, nha_ve_sinh, do_ban, ke_thua, mau_den, ta_khi, phong_thap, am_uot, phien_muon, dam_ta, dam_loan, noi_tam]
    benh_tat: [benh_an, phong_thap, doc_to]
```

## Principles

- Lục Thần **không tham dự** vào phán đoán cát hung — chỉ xác định tính chất, nguyên nhân.
- Kết hợp bắt buộc: **Lục Thân** (chuyện gì) + **Lục Thần** (tính chất như thế nào).
- Ví dụ: Hào Thê tài (tiền) + Thanh Long → tiền chính đáng, hỷ sự; + Huyền Vũ → tiền ám muội, dễ bị trộm.
- Chỉ cần nhớ thần khởi đầu tại hào 1 theo Nhật can, rồi xoay theo thứ tự: Long → Tước → Trần → Xà → Hổ → Vũ.
- Ngũ hành của Lục Thần thường không xét sinh khắc với nhau trong luận đoán thực tế.


<!-- merged in YAML below -->
```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Luc Than khong tham du vao phan doan cat hung — chi xac dinh tinh chat, nguyen nhan."
  - id: p2
    rule: "Ket hop bat buoc: Luc Than (chuyen gi) + Luc Than-6gods (tinh chat nhu the nao)."
  - id: p3
    rule: "Vi du: Hao The tai + Thanh Long → tien chinh dang; + Huyen Vu → tien am muoi, de bi trom."
  - id: p4
    rule: "Chi can nho than khoi tai hao 1 theo Nhat can, roi xoay: Long-Tuoc-Tran-Xa-Ho-Vu."
  - id: p5
    rule: "Ngu hanh cua Luc Than thuong khong xet sinh khac voi nhau trong luan doan thuc te."
```

## Glossary

- luc_than_6gods: Sáu vị thần (六神/六獸) — Thanh Long, Chu Tước, Câu Trần, Đằng Xà, Bạch Hổ, Huyền Vũ.
- nhat_can: Thiên can của ngày bói — yếu tố duy nhất xác định Lục Thần.
- than_khoi: Thần bắt đầu tại Sơ hào — xác định từ Nhật can.
- phuong_vi: Vị trí không gian mà thần đại diện (trái, phải, trước, sau, giữa, mặt trái).
- tinh_chat: Đặc trưng chất lượng sự việc do thần mang lại — không phải tốt/xấu mà là bản chất.


<!-- merged in YAML below -->
```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: luc_than_6gods
    def: "Sau vi than (六神/六獸): Thanh Long, Chu Tuoc, Cau Tran, Dang Xa, Bach Ho, Huyen Vu."
  - term: nhat_can
    def: "Thien can cua ngay boi — yeu to duy nhat xac dinh Luc Than (6-gods)."
  - term: than_khoi
    def: "Than bat dau tai So hao — xac dinh tu Nhat can."
  - term: phuong_vi
    def: "Vi tri khong gian ma than dai dien (trai, phai, truoc, sau, giua, mat trai)."
  - term: tinh_chat
    def: "Dac trung chat luong su viec do than mang lai — khong phai tot/xau ma la ban chat."
```
