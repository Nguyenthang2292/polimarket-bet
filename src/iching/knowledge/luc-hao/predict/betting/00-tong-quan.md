# Du doan danh bac, ca do: tong quan cho agent

## Metadata

```yaml
# TYPE: metadata | source_map
# SECTION: document_metadata
id: betting_tong_quan_v2
version: "2.0.0"
content_hash: "" # sha256sum 00-tong-quan.md | cut -c1-16
language: vi
domain: iching
topic: du_doan_danh_bac_ca_do_tong_quan
status: active
last_updated: 2026-03-23
source_type: summary
source_coverage:
  primary_source:
    - Luc hao tai van bi phap - Gia Binh Nhien, pages 205-217
    - Luc hao Kinh te du trac hoc - Vuong Ho Ung, pages 221-230
  direct_from_source:
    - phan_biet_du_doan_betting_vs_tai_van
    - nguyen_tac_the_tai_thuoc_ve_dau
    - diem_khieu_tong_quat
    - bon_quy_tac_chinh_doi_khang
    - xo_so_ve_so_may_danh_bac
    - dua_ngua_xep_hang
    - tim_ma_so_mark_six
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - routing_rules_cho_7_files_con
    - phan_biet_2_nhanh_doi_khang_vs_lottery
parsing_hint:
  primary_sections:
    - schema
    - betting_type_classifier
    - foundation
    - routing_rules
    - principles
  preferred_lookup_keys:
    - rule
    - condition
    - effect
    - betting_type
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - Luc hao tai van bi phap - Gia Binh Nhien, pages 205-217
    - Luc hao Kinh te du trac hoc - Vuong Ho Ung, pages 221-230
  recommended_chunk_units:
    - betting_type_classifier
    - foundation
    - routing_rules
    - principles
  retrieval_aliases:
    - du doan danh bac
    - du doan ca do
    - choi bai
    - thang thua
    - betting prediction
    - gambling prediction
    - xo so
    - ve so
    - trung thuong
    - dua ngua
    - mark six
    - may danh bac
    - tim ma so
  should_link_with:
    - 01-tai-o-the-cung.md
    - 02-tai-o-ung-cung.md
    - 03-tai-dong-sinh-nguoi-khac.md
    - 04-quan-huynh-cung-dong.md
    - 05-xo-so-ve-so.md
    - 06-dua-ngua-xep-hang.md
    - 07-tim-ma-so.md
  reference_links:
    - reference/04-luc-than.md
    - reference/06-the-ung.md
    - reference/07-dung-than.md
    - reference/08-phi-phuc.md
  caution:
    - du_doan_betting_KHAC_HOAN_TOAN_voi_du_doan_tai_van_thong_thuong
    - the_tai_vuong_khong_nhat_thiet_thang_co_the_nguoc_lai
    - phai_xac_dinh_the_tai_thuoc_ve_ai_truoc_khi_phan_doan
    - doi_khang_dung_logic_dao_nguoc_lottery_dung_logic_chuan_KHONG_TRON_LAN
```

## Source Boundary

- File nay giu ownership cho cac nguyen tac tong quat: phan biet du doan betting voi du doan tai van, va routing logic den 7 file con.
- NHANH 1 - doi khang (co doi thu truc tiep): xem `01` den `04` theo logic dao nguoc cua Gia Binh Nhien.
- NHANH 2 - lottery/xo so (khong co doi thu truc tiep): xem `05` den `07` theo logic chuan cua Vuong Ho Ung.
- Cac khai niem nen tang nhu luc than, The/Ung, dung than, phi phuc: xem cac file reference tuong ung.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - phan_biet_betting_vs_tai_van
    - phan_loai_doi_khang_vs_lottery
    - nguyen_tac_the_tai_thuoc_ve_dau
    - routing_logic_7_files
  delegates_to:
    # NHANH 1: doi khang - logic dao nguoc (Gia Binh Nhien)
    - 01-tai-o-the-cung.md: rule_1_tai_o_the_cung_la_von_cua_ta
    - 02-tai-o-ung-cung.md: rule_2_tai_o_ung_cung_la_tien_doi_phuong
    - 03-tai-dong-sinh-nguoi-khac.md: rule_3_the_tai_dong_sinh_nguoi_khac
    - 04-quan-huynh-cung-dong.md: rule_4_quan_huynh_cung_dong
    # NHANH 2: lottery - logic chuan (Vuong Ho Ung)
    - 05-xo-so-ve-so.md: xo_so_ve_so_may_danh_bac_the_tai_suy_vuong_chuan
    - 06-dua-ngua-xep-hang.md: dua_ngua_quan_quy_xep_hang
    - 07-tim-ma-so.md: mark_six_tim_ma_so_tu_dia_chi
```

## Schema

```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
foundation_fields:
  - id
  - rule

betting_type_classifier_fields:
  - betting_type
  - description
  - co_doi_thu
  - logic_phan_doan
  - dung_than
  - route_nhanh

routing_rule_fields:
  - rule
  - condition
  - route_to
  - effect
```

## Betting Type Classifier

**Buoc dau tien khi nhan cau hoi betting la xac dinh dung loai hinh danh bac.**

| betting_type | description | co_doi_thu | logic_phan_doan | dung_than | route_nhanh |
| --- | --- | --- | --- | --- | --- |
| doi_khang | Choi bai, ca do tay doi, co nguoi thang nguoi thua truc tiep | Co (= hao Ung) | DAO NGUOC: Tai vuong chua chac thang, xem Tai thuoc ve ai | The Tai (vi tri The/Ung) | NHANH 1: 01-04 |
| xo_so_ve_so | Xo so, ve so, may danh bac dien tu | Khong | CHUAN: The Tai vuong = trung, suy = khong trung | The Tai (suy vuong tieu chuan) | NHANH 2: 05 |
| dua_ngua | Ca cuoc dua ngua, thi dau co xep hang | Khong (xep hang) | CHUAN: Quan Quy vuong = hang cao | Quan Quy (hang/thu bac) | NHANH 2: 06 |
| tim_ma_so | Xo so Mark Six, can tim so cu the | Khong | Ky thuat dac biet: phan tich dia chi trong que | The Tai + tim chi | NHANH 2: 07 |

```yaml
# TYPE: data | betting_type_classifier
# SECTION: betting_type_classifier
betting_type_classifier:
  - betting_type: doi_khang
    description: choi_bai_ca_do_tay_doi_co_nguoi_thang_nguoi_thua_truc_tiep
    co_doi_thu: true
    logic_phan_doan: DAO_NGUOC_Tai_vuong_chua_chac_thang_xem_Tai_thuoc_ve_ai
    dung_than: The_Tai_vi_tri_The_Ung
    route_nhanh: NHANH_1_files_01_den_04
  - betting_type: xo_so_ve_so
    description: xo_so_ve_so_may_danh_bac_dien_tu
    co_doi_thu: false
    logic_phan_doan: CHUAN_The_Tai_vuong_trung_suy_khong_trung
    dung_than: The_Tai_suy_vuong_tieu_chuan
    route_nhanh: NHANH_2_file_05
  - betting_type: dua_ngua
    description: ca_cuoc_dua_ngua_thi_dau_co_xep_hang
    co_doi_thu: false
    logic_phan_doan: CHUAN_Quan_Quy_vuong_hang_cao
    dung_than: Quan_Quy_hang_thu_bac
    route_nhanh: NHANH_2_file_06
  - betting_type: tim_ma_so
    description: xo_so_mark_six_can_tim_so_cu_the
    co_doi_thu: false
    logic_phan_doan: KY_THUAT_DAC_BIET_phan_tich_dia_chi_trong_que
    dung_than: The_Tai_cong_tim_chi
    route_nhanh: NHANH_2_file_07
```

## Foundation

- Du doan danh bac, ca do KHAC voi du doan tai van thong thuong.
- Trong du doan tai van, The Tai vuong tuong thuong la tot, bi khac thuong la xau. Trong betting thi khong the ket luan theo cach nay.
- Mau chot cua du doan betting la xac dinh The Tai trong que THUOC VE AI (ta hay doi phuong), roi xem dong tien cuoi cung chay ve dau.
- Cach dung sinh khac The/Ung de dinh thang thua CHI DUNG cho tro choi khong lien quan den tien. Khi co tien thang thua, PHAI lay The Tai da duoc giai ma de phan doan.
- Phuong phap dinh vi gom 2 buoc: (1) xem The Tai la tien cua ai, (2) xem tien nay cuoi cung chuyen vao dau.

```yaml
# TYPE: data | foundation
# SECTION: core_definition
foundation:
  - id: f1
    rule: "Du doan betting KHAC HOAN TOAN voi du doan tai van thong thuong."
  - id: f2
    rule: "Mau chot: xac dinh The tai trong que THUOC VE AI (ta hay doi phuong), roi xem tien do chay ve dau."
  - id: f3
    rule: "Co phap The Ung sinh khac chi dung cho tro choi khong lien quan tien. Co tien thang thua phai lay The tai duoc mat ma phan doan."
  - id: f4
    rule: "Phuong phap dinh vi: (1) xem The tai la tien cua ai, (2) xem tien nay cuoi cung chuyen vao dau."
  - id: f5
    rule: "The tai vuong khong nhat thiet thang, bi khac khong nhat thiet thua - phu thuoc vao vi tri va chieu tac dong."
```

## Routing Rules

### NHANH 1: Doi khang (logic dao nguoc) - Gia Binh Nhien

| rule | condition | route_to | effect |
| --- | --- | --- | --- |
| tai_o_the_cung | The tai xuat hien o The cung (hoac phuc tang tai The cung) | 01-tai-o-the-cung.md | Tai nay la von cua ta |
| tai_o_ung_cung | The tai xuat hien o Ung cung (hoac phuc tang tai Ung cung) | 02-tai-o-ung-cung.md | Tai nay la von cua doi phuong |
| tai_dong_sinh_nguoi_khac | The tai phat dong/am dong/lam Nhat Nguyet sinh hao Ung hoac hao dong | 03-tai-dong-sinh-nguoi-khac.md | Tien dang chay sang nguoi khac, cach doan dao nguoc |
| quan_huynh_cung_dong | Hao Quan dong tiet khi Tai + Huynh de dong khac che | 04-quan-huynh-cung-dong.md | Nguoc lai la thang |

### NHANH 2: Lottery / Xo so (logic chuan) - Vuong Ho Ung

| rule | condition | route_to | effect |
| --- | --- | --- | --- |
| xo_so_ve_so_may_danh_bac | Cau hoi xem trung thuong hay khong, khong co doi thu truc tiep | 05-xo-so-ve-so.md | The Tai vuong = trung, suy = khong trung |
| dua_ngua_xep_hang | Ca cuoc dua ngua, can biet ngua nao ve nhat/hang cao | 06-dua-ngua-xep-hang.md | Quan Quy vuong hao vi cao = hang cao |
| tim_ma_so_mark_six | Can du doan con so cu the de chon so | 07-tim-ma-so.md | Phan tich dia chi trong que tim ma so |

```yaml
# TYPE: data | routing_rules
# SECTION: routing_rules
routing_rules:
  # NHANH 1: doi khang - logic dao nguoc
  - rule: tai_o_the_cung
    nhanh: doi_khang
    condition: the_tai_xuat_hien_o_the_cung_hoac_phuc_tang_tai_the_cung
    route_to: 01-tai-o-the-cung.md
    effect: tai_nay_la_von_cua_ta
  - rule: tai_o_ung_cung
    nhanh: doi_khang
    condition: the_tai_xuat_hien_o_ung_cung_hoac_phuc_tang_tai_ung_cung
    route_to: 02-tai-o-ung-cung.md
    effect: tai_nay_la_von_cua_doi_phuong
  - rule: tai_dong_sinh_nguoi_khac
    nhanh: doi_khang
    condition: the_tai_phat_dong_am_dong_lam_nhat_nguyet_sinh_hao_ung_hoac_hao_dong
    route_to: 03-tai-dong-sinh-nguoi-khac.md
    effect: tien_dang_chay_sang_nguoi_khac_cach_doan_dao_nguoc
  - rule: quan_huynh_cung_dong
    nhanh: doi_khang
    condition: hao_quan_dong_tiet_khi_tai_va_huynh_de_dong_khac_che
    route_to: 04-quan-huynh-cung-dong.md
    effect: nguoc_lai_la_thang
  # NHANH 2: lottery - logic chuan
  - rule: xo_so_ve_so_may_danh_bac
    nhanh: lottery
    condition: cau_hoi_trung_thuong_hay_khong_khong_co_doi_thu_truc_tiep
    route_to: 05-xo-so-ve-so.md
    effect: the_tai_vuong_trung_suy_khong_trung
  - rule: dua_ngua_xep_hang
    nhanh: lottery
    condition: ca_cuoc_dua_ngua_can_biet_ngua_nao_ve_nhat
    route_to: 06-dua-ngua-xep-hang.md
    effect: quan_quy_vuong_hao_vi_cao_hang_cao
  - rule: tim_ma_so_mark_six
    nhanh: lottery
    condition: can_du_doan_so_cu_the_de_chon_ma_so
    route_to: 07-tim-ma-so.md
    effect: phan_tich_dia_chi_trong_que_tim_ma_so
```

## Diem Khieu (Quick Reference)

- Tai o The cung la von cua ta; Tai o Ung cung la von cua doi phuong.
- The Tai ton thuong thi doi phuong thang; Ung Tai sinh The thi ben ta thang.
- Phuong phap nay co the dat xac suat trung tu 70% tro len neu van dung thuan thuc.

```yaml
# TYPE: data | quick_reference
# SECTION: diem_khieu
diem_khieu:
  - rule: "Tai o The cung la von cua ta, Tai o Ung cung von cua doi phuong."
  - rule: "The Tai ton thuong doi phuong thang, Ung Tai sinh The ben ta thang."
  - rule: "Xac suat trung 70%+ neu van dung thuan thuc 4 nguyen tac chinh."
```

## Principles

- Du doan betting va du doan tai van KHONG giong nhau. Nhieu khi The Tai cang bi khac che thi lai cang thang nhieu; nguoc lai, The Tai cang vuong tuong co khi lai thua cang nhieu.
- Neu van ap dung cach doan cua tai van thong thuong, thay Tai vuong thi doan thang, thay The Tai bi khac thi doan thua, ket qua thuong se sai.
- Can phan biet ro 2 nhanh: doi khang (co doi thu = Ung) va lottery (khong co doi thu truc tiep). Hai nhanh dung logic NGUOC NHAU, TUYET DOI KHONG TRON LAN.
- Nhanh doi khang dung logic dao nguoc: The Tai vuong chua chac thang.
- Nhanh lottery dung logic chuan: The Tai vuong = trung thuong, suy = khong trung. Rieng dua ngua thi Quan Quy vuong, hao vi cao = hang cao.
- Xo so co the gieo que lien tuc, nhung khong nen qua 2-3 que, vi thong tin que de bi anh huong.

```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Du doan betting va du doan tai van KHONG giong nhau."
  - id: p2
    rule: "The tai vuong chua chac thang, bi khac chua chac thua - chi dung cho nhanh doi khang."
  - id: p3
    rule: "Phan biet 2 nhanh: doi khang (01-04) va lottery (05-07). TUYET DOI KHONG TRON LAN."
  - id: p4
    rule: "Nhanh doi khang: logic dao nguoc. Nhanh lottery: logic chuan."
  - id: p5
    rule: "Xo so: khong gieo que lien tuc nhieu, toi da 2-3 que thi thong tin bi anh huong."
  - id: p6
    rule: "Bon nguyen tac doi khang la Chan truyen mot cau - don gian nhung dat 70%+ neu thuan thuc."
```
