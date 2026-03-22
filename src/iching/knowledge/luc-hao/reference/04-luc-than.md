# Luc Than: du lieu chuan hoa cho agent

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
source_coverage:
  primary_source: general_iching_foundation
  direct_from_source:
    - luc_than_definitions
    - assignment_rules_per_quai
    - fixtures_lookup_table
  normalized_or_inferred_structure:
    - schema_metadata_cho_agent
    - yaml_hoa_de_parse
note: >
  Luc Than (six_relations) = Sau moi quan he than toc - PHAN BIET voi Luc Than 6 gods (six_gods)
  o file 05-luc-than-6-gods.md. Ca hai cach goi de nham lan sau khi bo dau, nhung
  khac hoan toan ve chuc nang: Luc Than xac dinh DOI TUONG luan doan,
  Luc Than 6 gods xac dinh TINH CHAT su viec. Khi luan que hoan chinh phai ket hop
  them The/Ung o file 06-the-ung.md de biet hao nao la ta, hao nao la doi tuong doi ung.
parsing_hint:
  primary_sections:
    - schema
    - rules
    - elements
    - relationships
    - fixtures
    - principles
  preferred_lookup_keys:
    - code
    - name_vi
    - ngu_hanh_relation
```

## Retrieval Notes

```yaml
# TYPE: retrieval | provenance
# SECTION: retrieval_notes
retrieval_notes:
  verified_from:
    - general_iching_foundation
  recommended_chunk_units:
    - rules
    - elements
    - relationships
    - fixtures
  retrieval_aliases:
    - lục thân
    - sáu quan hệ thân tộc
    - phụ mẫu huynh đệ thê tài tử tôn quan quỷ
    - six relations
  should_link_with:
    - src/iching/knowledge/luc-hao/reference/03-bat-quai.md
    - src/iching/knowledge/luc-hao/reference/05-luc-than-6-gods.md
    - src/iching/knowledge/luc-hao/reference/06-the-ung.md
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md
  caution:
    - luc_than_xac_dinh_doi_tuong_khac_luc_than_6_gods_xac_dinh_tinh_chat_khong_nham_lan
    - ket_hop_the_ung_o_06_de_biet_hao_nao_la_ta_hao_nao_la_doi_tuong
```

## Source Boundary

- file này giữ ownership cho định nghĩa lục thân, quy tắc gán lục thân và bảng fixtures tra cứu.
- lớp tính chất (tinh chất) của sự việc: xem `05-luc-than-6-gods.md`.
- chọn dụng thần theo lục thân: xem `07-dung-than.md`.
- vị trí thế/ứng: xem `06-the-ung.md`.

```yaml
# TYPE: provenance | boundary
# SECTION: source_boundary
source_boundary:
  owns:
    - luc_than_definitions
    - luc_than_assignment_rules
    - luc_than_scope_per_relation
    - fixtures_lookup_all_quai
  delegates_to:
    - src/iching/knowledge/luc-hao/reference/05-luc-than-6-gods.md: tinh_chat_quality_layer
    - src/iching/knowledge/luc-hao/reference/07-dung-than.md: dung_than_selection_by_luc_than
    - src/iching/knowledge/luc-hao/reference/06-the-ung.md: the_ung_position_layer
```

## Schema

<!-- merged in YAML below -->
```yaml
# TYPE: schema | field_definitions
# SECTION: element_schema
element_fields:
  - code               # ma dinh danh ASCII khong dau
  - name_vi            # ten chuan hoa ASCII khong dau
  - viet_tat           # viet tat thuong dung trong luan doan
  - ngu_hanh_relation  # quan he ngu hanh cua hao so voi Ban Cung
  - con_nguoi          # dai dien ve con nguoi
  - su_vat             # dai dien ve su vat / su viec
  - co_the             # bo phan co the tuong ung
  - chu_thich          # ban chat cot loi (dung de suy luan)
```

## Rules (Quy tac xac dinh Luc Than)

Muon an Luc Than, truoc het phai xac dinh que thuoc **ban cung** nao.

Sau do lay **ngu hanh cua hao** (tu Dia chi nap vao hao) so sanh voi **ngu hanh cua Ban Cung**:

| ngu_hanh_relation | code | name_vi |
| --- | --- | --- |
| Cung ngu hanh voi Ban Cung (ngang hang) | huynh_de | Huynh de |
| Hao **sinh** Ban Cung (nuoi duong ta) | phu_mau | Phu mau |
| Ban Cung **sinh** hao (ta sinh ra) | tu_ton | Tu ton |
| Hao **khac** Ban Cung (kiem toa ta) | quan_quy | Quan quy |
| Ban Cung **khac** hao (ta doat lay) | the_tai | The tai |

### Rule For Bien Que

- Neu que co `que_bien`, Luc Than cua cac hao bien van an theo **ngu hanh cua chu que / ban cung chu**.
- Khong doi sang ngu hanh cua cung ma `que_bien` roi vao.

```yaml
# TYPE: data | rule_map
# SECTION: luc_than_rules
rules:
  - ngu_hanh_relation: cung_ngu_hanh
    description: Hao co ngu hanh bang Ban Cung -> Huynh de
    code: huynh_de
  - ngu_hanh_relation: hao_sinh_ban_cung
    description: Hao sinh Ban Cung -> Phu mau
    code: phu_mau
  - ngu_hanh_relation: ban_cung_sinh_hao
    description: Ban Cung sinh hao -> Tu ton
    code: tu_ton
  - ngu_hanh_relation: hao_khac_ban_cung
    description: Hao khac Ban Cung -> Quan quy
    code: quan_quy
  - ngu_hanh_relation: ban_cung_khac_hao
    description: Ban Cung khac hao -> The tai
    code: the_tai

rule_for_bien_que:
  based_on: chu_que_ban_cung
  applies_to: [chu_que, que_bien]
  rule: "Luc Than cua que bien van an theo ngu hanh cua chu que / ban cung chu."
```

## Elements

| code | name_vi | viet_tat | ngu_hanh_relation | con_nguoi | su_vat | co_the | chu_thich |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **huynh_de** | Huynh de | Huynh | cung_ngu_hanh | Anh chi em, ban be, dong nghiep, doi thu canh tranh | Canh tranh, thi phi, hao ton tien bac, cuop boc, danh bac, cach tro, rui ro, phong van, mon ho, nha ve sinh, vach tuong, tham tai, tranh doat | Canh tay, chan, rang, da day, vai, bang quang, an khong tieu, tieu hoa khong tot | Bang vai voi ta / Canh tranh / Hao tai |
| **phu_mau** | Phu mau | Phu | hao_sinh_ban_cung | Bo me, ong ba noi ngoai, bac, co, di, chu, cau, thay giao, bo me nuoi, bo me vo/chong, truong boi, nguoi gia, cap tren | Thien dia, tho dia, nha cua, xe co, xe lua, thuyen, tau may bay, hop dong, thu tu, bang cap, quan ao, giay mu, vai voc, ao mua, du, khau trang, mua tuyet, bao cao, van chuong, van kien, thu tich, bao chi, tin tuc, tin hieu, truong hoc, benh vien, phan mo, thanh tri, tuong vay, phong xa, kien truc cong trinh, phong benh, dem chan, ga giuong, don vi lam viec, nha mon | Dau, mat, nguc, lung, bung, mong | Sinh ra ta / Bao boc ta / Thong tin |
| **tu_ton** | Tu ton | Tu | ban_cung_sinh_hao | Con cai, tre con, chau chat, hau boi, hoc tro, bac si, tang dao, nguoi xuat gia, giao do, binh si, cong an, khi cong su, vu ba, thay cung, luong tuong | Niem vui, giai tri, thuoc chua benh, binh an, phuc than, duong xa, hanh lang, nang, tai nguyen, dong vat, nhat nguyet tinh than, uong ruou, khoai hoat, vo tu vo lu, dinh duong, duoc pham, nhu phong, ngu quan, tieu tien, chu phu, thuc quan, duong ho hap | Mat, tai, mui, mieng, ruot, bo phan sinh duc, khi quan, mach mau, lo chan long, cot tuy | Ta sinh ra / Thu bac kem ta / Phuc than |
| **quan_quy** | Quan quy | Quan/Quy | hao_khac_ban_cung | Chong (voi nu), nam gioi, quan phu, cong an, tu phap, chinh quyen, lanh dao cap tren, ke xau, trom cuop, tu tron trai, loan dang, ma quy, quan chuc, chu nhan, thi the, nguoi chet | Cong danh, thu hang, danh tu, nghe nghiep, chuc nghiep, hoc tap, benh tat, tai hoa, lo au, u sau, phien nao, kien tung, virus, loi dien, suong mu, khoi | O benh, tap niem | Khac ta / Cong viec / Tai hoa |
| **the_tai** | The tai | Tai | ban_cung_khac_hao | Vo (voi nam), nu tinh, ban gai, nguoi yeu nu, no boc, bao mau, nguoi hau, tuy tung, nhan vien tam thoi | Tien bac, tai san, tai chinh, kinh te, do vat, luong thuc, hang hoa, gia ca, tien luong, thu nhap, thu lao, phi ton, dao ly, nha kho, lo, phong bep, thuc vat, do cuoi, bong loc, tang vat, trang bi vat pham, chau bau, do trang suc, vat dung hang ngay, troi nang, am thuc, ho hap, bai tiet | Toc, huyet dich, mo hoi, nuoc mat, eo, hau mon, sua tuoi, nuoc mui, nuoc bot | Ta sai khien / Tien bac |

<!-- merged in YAML below -->
## Elements (YAML for extraction)

```yaml
# TYPE: data | core_elements
# SECTION: luc_than_data
luc_than:
  - code: huynh_de
    name_vi: Huynh de
    viet_tat: Huynh
    ngu_hanh_relation: cung_ngu_hanh
    con_nguoi: [anh_chi_em, ban_be, dong_nghiep, doi_thu_canh_tranh]
    su_vat: [canh_tranh, thi_phi, hao_ton_tien_bac, cuop_boc, danh_bac, cach_tro, rui_ro, phong_van, mon_ho, nha_ve_sinh, vach_tuong, tham_tai, tranh_doat]
    co_the: [canh_tay, chan, rang, da_day, vai, bang_quang, an_khong_tieu, tieu_hoa_khong_tot]
    chu_thich: "Bang vai voi ta / Canh tranh / Hao tai"

  - code: phu_mau
    name_vi: Phu mau
    viet_tat: Phu
    ngu_hanh_relation: hao_sinh_ban_cung
    con_nguoi: [bo_me, ong_ba_noi_ngoai, bac_co_di_chu_cau, thay_giao, bo_me_nuoi, bo_me_vo_chong, truong_boi, nguoi_gia, cap_tren]
    su_vat: [thien_dia, tho_dia, nha_cua, xe_co, xe_lua, thuyen, tau_may_bay, hop_dong, thu_tu, bang_cap, quan_ao, giay_mu, vai_voc, ao_mua, du_che_mua, khan_khau_trang, mua_tuyet, bao_cao, van_chuong_van_kien, thu_tich_bao_chi, tin_tuc_tin_hieu, truong_hoc, benh_vien, phan_mo, thanh_tri, tuong_vay, phong_xa, kien_truc_cong_trinh, phong_benh, dem_chan_ga_giuong, don_vi_lam_viec, nha_mon]
    co_the: [dau, mat, nguc, lung, bung, mong]
    chu_thich: "Sinh ra ta / Bao boc ta / Thong tin"

  - code: tu_ton
    name_vi: Tu ton
    viet_tat: Tu
    ngu_hanh_relation: ban_cung_sinh_hao
    con_nguoi: [con_cai, tre_con, chau_chat, hau_boi, hoc_tro, bac_si, tang_dao_nguoi_xuat_gia, giao_do, binh_si, cong_an, khi_cong_su, vu_ba, thay_cung, luong_tuong]
    su_vat: [niem_vui, giai_tri, thuoc_chua_benh, binh_an, phuc_than, duong_xa, hanh_lang, nang, tai_nguyen, dong_vat, nhat_nguyet_tinh_than, uong_ruou, khoai_hoat, vo_tu_vo_lu, dinh_duong, duoc_pham, nhu_phong, ngu_quan, tieu_tien, chu_phu, thuc_quan, duong_ho_hap]
    co_the: [mat, tai, mui, mieng, ruot, bo_phan_sinh_duc, khi_quan, mach_mau, lo_chan_long, cot_tuy]
    chu_thich: "Ta sinh ra / Thu bac kem ta / Phuc than (khac Quan quy)"

  - code: quan_quy
    name_vi: Quan quy
    viet_tat: Quan
    ngu_hanh_relation: hao_khac_ban_cung
    con_nguoi: [chong_voi_nu, nam_nhan, quan_phu, cong_an, tu_phap, chinh_quyen, lanh_dao_cap_tren, ke_xau, trom_cuop, tu_tron_trai, loan_dang, ma_quy, quan_chuc, chu_nhan, thi_the_nguoi_chet]
    su_vat: [cong_danh, thu_hang_danh_tu, nghe_nghiep, chuc_nghiep, hoc_tap, benh_tat, tai_hoa, lo_au, uu_sau, phien_nao, kien_tung, virus, loi_dien, suong_mu, khoi]
    co_the: [o_benh, tap_niem]
    chu_thich: "Khac ta / Cong viec / Tai hoa"

  - code: the_tai
    name_vi: The tai
    viet_tat: Tai
    ngu_hanh_relation: ban_cung_khac_hao
    con_nguoi: [vo_voi_nam, nu_tinh, ban_gai, nguoi_yeu_nu, no_boc, bao_mau, nguoi_hau, tuy_tung, nhan_vien_tam_thoi]
    su_vat: [tien_bac, tai_san, tai_chinh, kinh_te, do_vat, luong_thuc, hang_hoa, gia_ca, tien_luong, thu_nhap, thu_lao, phi_ton, dao_ly, nha_kho, lo_phong_bep, thuc_vat, do_cuoi, bong_loc, tang_vat, trang_bi_vat_pham, chau_bau, do_trang_suc, vat_dung_hang_ngay, troi_nang, am_thuc, ho_hap, bai_tiet]
    co_the: [toc, huyet_dich, mo_hoi, nuoc_mat, eo, hau_mon, sua_tuoi, nuoc_mui, nuoc_bot]
    chu_thich: "Ta sai khien / Tien bac"
```

## Relationships

### Tuong sinh cua Luc Than

> Tu ton -> The tai -> Quan quy -> Phu mau -> Huynh de -> Tu ton (vong tron)

| from | to | explanation |
| --- | --- | --- |
| tu_ton | the_tai | Niem vui, sang tao sinh ra tien bac. |
| the_tai | quan_quy | Dung tien bac cau cong danh, chuc vu. |
| quan_quy | phu_mau | Chuc vu, quyen luc bao ve nha cua, van bang. |
| phu_mau | huynh_de | Cha me nuoi duong anh em. |
| huynh_de | tu_ton | Anh em cung bao lo cho con chau. |

### Tuong khac cua Luc Than

> Tu ton |- Quan quy |- Huynh de |- The tai |- Phu mau |- Tu ton (vong tron)

| from | to | explanation |
| --- | --- | --- |
| tu_ton | quan_quy | Thuoc tieu tru benh tat; con cai chong doi quan lai. |
| quan_quy | huynh_de | Ap luc cong viec, chinh quyen trung tri ke xau. |
| huynh_de | the_tai | Ban be lam hao tan tien bac, tai san. |
| the_tai | phu_mau | Tien bac lam anh huong danh du, nha cua, viec hoc. |
| phu_mau | tu_ton | Ky luat cha me kiem che su vui choi cua con cai. |

<!-- merged in YAML below -->
```yaml
# TYPE: data | relationships
# SECTION: luc_than_relationships
luc_than_tuong_sinh:
  - { from: tu_ton,   to: the_tai,  explanation: "Niem vui, sang tao sinh ra tien bac." }
  - { from: the_tai,  to: quan_quy, explanation: "Dung tien bac cau cong danh, chuc vu." }
  - { from: quan_quy, to: phu_mau,  explanation: "Chuc vu bao ve nha cua, van bang." }
  - { from: phu_mau,  to: huynh_de, explanation: "Cha me nuoi duong anh em." }
  - { from: huynh_de, to: tu_ton,   explanation: "Anh em bao lo cho con chau." }

luc_than_tuong_khac:
  - { from: tu_ton,   to: quan_quy, explanation: "Thuoc tieu tru benh tat; con cai chong doi quan lai." }
  - { from: quan_quy, to: huynh_de, explanation: "Ap luc cong viec, chinh quyen trung tri ke xau." }
  - { from: huynh_de, to: the_tai,  explanation: "Ban be lam hao tan tien bac, tai san." }
  - { from: the_tai,  to: phu_mau,  explanation: "Tien bac anh huong danh du, nha cua, viec hoc." }
  - { from: phu_mau,  to: tu_ton,   explanation: "Ky luat cha me kiem che vui choi cua con cai." }
```

## Fixtures

### Fixture 1: thuy_phong_tinh

- `chu_que`: `thuy_phong_tinh`
- `ban_cung`: `chan`
- `ngu_hanh_ban_cung`: `moc`
- `the_hao = 5`, `ung_hao = 2`

| hao | dia_chi | relation_to_ban_cung | luc_than |
| --- | --- | --- | --- |
| 1 | suu  | ban_cung_khac_hao | the_tai |
| 2 | hoi  | hao_sinh_ban_cung | phu_mau |
| 3 | dau  | hao_khac_ban_cung | quan_quy |
| 4 | than | hao_khac_ban_cung | quan_quy |
| 5 | tuat | ban_cung_khac_hao | the_tai |
| 6 | ty   | hao_sinh_ban_cung | phu_mau |

### Fixture 2: thuy_trach_tiet -> thuy_dia_ty

- `chu_que`: `thuy_trach_tiet`
- `que_bien`: `thuy_dia_ty`
- `ban_cung_chu`: `kham`
- Quy tac nhan manh: `que_bien` van an Luc Than theo `ban_cung_chu = kham`
- Hao dong mau:
  - `hao 1`: `ti_hoa -> mui_tho`
  - `hao 2`: `mao_moc -> ti_hoa`

```yaml
# TYPE: data | fixtures
# SECTION: fixtures
fixtures:
  - fixture_id: fx_thuy_phong_tinh
    source_lines: [616, 662]
    chu_que_code: thuy_phong_tinh
    ban_cung: chan
    ngu_hanh_ban_cung: moc
    the_hao: 5
    ung_hao: 2
    line_mappings:
      - { hao: 1, dia_chi: suu,  relation_to_ban_cung: ban_cung_khac_hao, luc_than: the_tai }
      - { hao: 2, dia_chi: hoi,  relation_to_ban_cung: hao_sinh_ban_cung, luc_than: phu_mau }
      - { hao: 3, dia_chi: dau,  relation_to_ban_cung: hao_khac_ban_cung, luc_than: quan_quy }
      - { hao: 4, dia_chi: than, relation_to_ban_cung: hao_khac_ban_cung, luc_than: quan_quy }
      - { hao: 5, dia_chi: tuat, relation_to_ban_cung: ban_cung_khac_hao, luc_than: the_tai }
      - { hao: 6, dia_chi: ty,   relation_to_ban_cung: hao_sinh_ban_cung, luc_than: phu_mau }

  - fixture_id: fx_thuy_trach_tiet_bien_ty
    source_lines: [669, 695]
    chu_que_code: thuy_trach_tiet
    bien_que_code: thuy_dia_ty
    ban_cung_chu: kham
    ngu_hanh_ban_cung: thuy
    rule_highlight: "que_bien_giu_nguyen_luc_than_theo_ban_cung_chu"
    moving_line_examples:
      - { hao: 1, from_dia_chi: ti,  from_luc_than: the_tai,  to_dia_chi: mui, to_luc_than: quan_quy }
      - { hao: 2, from_dia_chi: mao, from_luc_than: tu_ton,   to_dia_chi: ti,  to_luc_than: the_tai }
```

## Principles

- Truoc khi an Luc Than, phai xac dinh que thuoc **ban cung** nao.
- Luc Than la nhan loai suy cua hao, khong duoc hieu theo nghia than toc mat chu.
- An Luc Than dua hoan toan vao ngu hanh cua **Ban Cung** (que chu).
- Neu co **que bien**, Luc Than cua que bien van dua tren **ban cung chu que**.
- Sau khi an Luc Than, phai dat tung hao vao truc **The / Ung** de biet vai dien do thuoc ve ta hay thuoc ve doi phuong; xem `06-the-ung.md`.
- **Dung than** la hao Luc Than tuong ung voi noi dung cau hoi - phai chon dung truoc khi luan doan.

<!-- merged in YAML below -->
```yaml
# TYPE: data | rule_set
# SECTION: principles
principles:
  - id: p1
    rule: "Truoc khi an Luc Than, phai xac dinh que thuoc ban cung nao."
  - id: p2
    rule: "Luc Than la nhan loai suy cua hao, khong duoc hieu theo nghia than toc mat chu."
  - id: p3
    rule: "An Luc Than dua hoan toan vao ngu hanh cua Ban Cung (que chu)."
  - id: p4
    rule: "Neu co que bien, Luc Than cua que bien van dua tren ban cung chu que."
  - id: p5
    rule: "Sau khi an Luc Than, dat tung hao vao truc The/Ung de biet vai dien thuoc ve ta hay doi phuong."
    see: 06-the-ung.md
  - id: p6
    rule: "Dung than la hao Luc Than tuong ung voi noi dung cau hoi - phai chon dung truoc khi luan doan."
```

## Glossary

- ban_cung: Que chu (ban cung) - nguon goc so sanh ngu hanh de xac dinh Luc Than.
- dung_than: Hao Luc Than duoc chon lam muc tieu luan doan theo noi dung cau hoi.
- luc_than: He thong 5 danh hieu vai dien cua cac hao - Huynh de, Phu mau, Tu ton, Quan quy, The tai.
- the_ung: Truc chu-khach cua que; dung de biet Luc Than nao dang dung o vi tri ta va vi tri doi ung.
- phuc_than: Biet danh cua Tu ton - vi khac Quan quy (tai hoa, benh tat) nen la than binh an.


<!-- merged in YAML below -->
```yaml
# TYPE: data | glossary
# SECTION: glossary
glossary:
  - term: ban_cung
    def: "Que chu (ban cung) - nguon goc so sanh ngu hanh de xac dinh Luc Than."
  - term: dung_than
    def: "Hao Luc Than duoc chon lam muc tieu luan doan theo noi dung cau hoi."
  - term: luc_than
    def: "He thong 5 danh hieu vai dien cua cac hao: Huynh de, Phu Mau, Tu ton, Quan quy, The tai."
  - term: the_ung
    def: "Truc chu-khach cua que; dung de biet Luc Than nao dang o vi tri ta va doi phuong."
  - term: phuc_than
    def: "Biet danh cua Tu ton - vi khac Quan quy (tai hoa, benh tat) nen la than binh an."
```
