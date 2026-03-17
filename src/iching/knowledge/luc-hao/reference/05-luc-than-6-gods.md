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
| **thanh_long** | Thanh Long | Long | moc | trai | Cao quý & Cát tường | Xuất thân danh môn, giàu có, hiền lành, thanh cao, thông minh, háo sắc | Tiền tài, may mắn, vui sướng, tiệc tùng, ẩm thực, mỹ lệ, trang trí | Đau nhức, ngứa |
| **chu_tuoc** | Chu Tước | Tước | hoa | truoc | Khéo léo & Thị phi | Nói nhiều, xảo biện, hay cãi lộn, nóng nảy, nghề liên quan ngôn từ | Tin tức, văn thư, ấn tín, ca hát, kiện tụng, hỏa hoạn | Chứng viêm |
| **cau_tran** | Câu Trần | Trần | tho | giua | Trì trệ & Chính trực | Công chức, trung thực nhưng trì độn, cứng nhắc, lo lắng liên tục | Nhà cửa, đất đai (bất động sản), ruộng vườn, văn phòng, nhà tù, kiện tụng | Sưng vù, ung thư |
| **dang_xa** | Đằng Xà | Xà | tho | mat_trai | Quái dị & Dối trá | Tham lam, dối trá, tiểu nhân, tâm trí loạn lạc, hoảng sợ | Chuyện kỳ dị, ngoài ý muốn, dây thừng, sự việc phức tạp, bị bắt giữ | Lo sợ, ác mộng |
| **bach_ho** | Bạch Hổ | Hổ | kim | phai | Hung hãn & Uy quyền | Quả quyết, độc ác nhưng hào sảng, uy vũ, có quyền lực | Tai nạn, máu me, tang sự, đao kiếm, phẫu thuật, đường xá | Gãy xương, bệnh tai |
| **huyen_vu** | Huyền Vũ | Vũ | thuy | sau | Ám muội & Gian trá | Âm thầm, gian trá, trộm cắp, lừa đảo, kẻ cờ bạc, nội tâm khó đoán | Việc ngầm, thất thoát tài sản, nhà vệ sinh, tà khí, ẩm ướt, dâm loạn | Bệnh ẩn, độc tố |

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
    con_nguoi: [danh_mon, giau_co, hien_lanh, thanh_cao, thong_minh, hao_sac]
    su_vat: [tien_tai, may_man, vui_suong, tiec_tung, am_thuc, my_le, trang_tri]
    benh_tat: [dau_nhuc, ngua]

  - code: chu_tuoc
    name_vi: Chu Tước
    ten_tat: Tước
    ngu_hanh: hoa
    phuong_vi: truoc
    dac_diem: "Khéo léo & Thị phi"
    con_nguoi: [noi_nhieu, xao_bien, hay_cai_lon, nong_nay, nghe_ngon_tu]
    su_vat: [tin_tuc, van_thu, an_tin, ca_hat, kien_tung, hoa_hoan]
    benh_tat: [chung_viem]

  - code: cau_tran
    name_vi: Câu Trần
    ten_tat: Trần
    ngu_hanh: tho
    phuong_vi: giua
    dac_diem: "Trì trệ & Chính trực"
    con_nguoi: [cong_chuc, trung_thuc, tri_don, cung_nhac, lo_lang]
    su_vat: [nha_cua, dat_dai, ruong_vuon, van_phong, nha_tu, kien_tung]
    benh_tat: [sung_vu, ung_thu]

  - code: dang_xa
    name_vi: Đằng Xà
    ten_tat: Xà
    ngu_hanh: tho
    phuong_vi: mat_trai
    dac_diem: "Quái dị & Dối trá"
    con_nguoi: [tham_lam, doi_tra, tieu_nhan, tam_tri_loan_lac, hoang_so]
    su_vat: [chuyen_ky_di, ngoai_y_muon, day_thua, viec_phuc_tap, bi_bat_giu]
    benh_tat: [lo_so, ac_mong]

  - code: bach_ho
    name_vi: Bạch Hổ
    ten_tat: Hổ
    ngu_hanh: kim
    phuong_vi: phai
    dac_diem: "Hung hãn & Uy quyền"
    con_nguoi: [qua_quyet, doc_ac, hao_sang, uy_vu, co_quyen_luc]
    su_vat: [tai_nan, mau_me, tang_su, dao_kiem, phau_thuat, danh_nhau, duong_xa]
    benh_tat: [gay_xuong, benh_tai]

  - code: huyen_vu
    name_vi: Huyền Vũ
    ten_tat: Vũ
    ngu_hanh: thuy
    phuong_vi: sau
    dac_diem: "Ám muội & Gian trá"
    con_nguoi: [am_tham, gian_tra, trom_cap, lua_dao, co_bac, noi_tam_kho_doan]
    su_vat: [viec_ngam, that_thoat_tai_san, nha_ve_sinh, ta_khi, am_uot, dam_loan]
    benh_tat: [benh_an, doc_to]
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
