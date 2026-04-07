# TP Token Override Implementation To-Do

Nguồn yêu cầu: docs/tp-token-override-design.md
Ngày tạo: 2026-04-07
Mục tiêu: triển khai TP override theo token_id, runtime-only, cập nhật nóng trong scan loop, hiển thị cảnh báo OVERRIDE rõ ràng trên UI.

## Definition of Done tổng

- Per-token TP override hoạt động theo token_id, không theo market/outcome.
- Override chỉ tồn tại trong session, không ghi vào YAML, env, hoặc storage bền vững.
- Set và Clear có hiệu lực ở scan cycle kế tiếp khi engine đang chạy.
- Khi vị thế biến mất khỏi open positions thì override bị prune ngay.
- Cột Threshold luôn hiển thị threshold hiệu lực; nếu override thì có nhãn OVERRIDE màu đỏ hoặc cảnh báo tương đương.
- Trigger logic dùng effective threshold, không dùng global threshold cứng.
- Unit test và kiểm chứng manual pass theo checklist.

## Phase 0 - Chuẩn bị và baseline

- [x] Đọc lại docs/tp-token-override-design.md và chốt phạm vi không thay đổi.
- [ ] Chụp baseline hành vi hiện tại của tab Take Profit Positions bằng 1 vòng manual test.
- [x] Xác nhận test suite hiện có cho PositionTakeProfitService và panel TP.
- [x] Tạo branch làm việc theo quy ước team.

## Phase 1 - Service runtime override map

- [x] Thêm trường _target_pct_overrides kiểu dict[str, float] trong PositionTakeProfitService.
- [x] Thêm trường _override_lock kiểu threading.RLock.
- [x] Khởi tạo 2 trường mới tại constructor, đảm bảo không ảnh hưởng luồng init hiện tại.
- [x] Thêm hàm set_target_pct_override(token_id, target_pct) cập nhật map dưới lock.
- [x] Trong set_target_pct_override, gọi wake_event sau khi mutate thành công.
- [x] Thêm hàm clear_target_pct_override(token_id) trả về bool.
- [x] Trong clear_target_pct_override, gọi wake_event sau khi mutate.
- [x] Thêm hàm get_target_pct_override(token_id) trả về float hoặc None.
- [x] Thêm hàm prune_target_pct_overrides(active_token_ids) để xóa token stale.
- [x] Đảm bảo các hàm override chỉ thao tác runtime state, không chạm vào settings và config store.

## Phase 2 - Effective threshold và scan flow

- [x] Cập nhật build row để đọc override dưới lock với phạm vi lock ngắn.
- [x] Snapshot effective threshold ra biến local rồi mới tính toán PnL và row payload.
- [x] Tính đủ 4 giá trị: base_threshold_pct, override_threshold_pct, effective_threshold_pct, threshold_source.
- [x] Giữ threshold_pct là effective threshold để tương thích ngược.
- [x] Thêm has_override vào row payload.
- [x] Đổi will_trigger sang so sánh với effective threshold.
- [x] Cập nhật run scan cycle theo thứ tự: sync thành công -> lấy active_token_ids -> prune overrides và position_state cùng pass -> build rows.
- [x] Bổ sung guard rõ ràng cho sync failure để không prune nhầm khi lỗi mạng/API.
- [x] Rà soát sync_positions để phân biệt empty thật và failed sync.
- [x] Cập nhật publish triggered event để thêm threshold_source và base_threshold_pct.

## Phase 3 - GUI panel: hiển thị và thao tác override

- [x] Cập nhật render cột Threshold để hiển thị effective threshold.
- [x] Nếu threshold_source là override thì hiển thị thêm OVERRIDE với style cảnh báo đỏ.
- [x] Trong expanded row, thêm nhóm control TP Override gồm input %, nút Set, nút Clear.
- [x] Dùng tag ổn định theo token_id cho input, set button, clear button.
- [x] Trước khi tạo widget, kiểm tra tồn tại bằng does_item_exist để tránh recreate thừa khi row vẫn expanded.
- [x] Khi refresh row, cập nhật giá trị input bằng set_value thay vì recreate widget.
- [x] Nếu panel rebuild toàn bảng, tái tạo input với giá trị từ row payload override_threshold_pct.
- [x] Giữ expanded_rows làm nguồn sự thật cho trạng thái expanded.
- [x] Thêm callback set override nhận token_id và tag liên quan từ user_data.
- [x] Thêm callback clear override nhận token_id và tag liên quan từ user_data.

## Phase 4 - Validation, logging, fail-soft

- [x] Áp dụng validate numeric cho input override.
- [x] Áp dụng clamp min 0.1 và max 1000.0 giống global target.
- [x] Nếu input trống hoặc sai định dạng thì không mutate state và ghi warning log.
- [x] Nếu service unavailable thì ghi warning log và không optimistic update UI local.
- [x] Với clear khi không có override, xử lý idempotent và log ngắn gọn.
- [x] Đảm bảo thao tác set/clear vẫn cho phép khi engine tạm dừng, miễn service object tồn tại.

## Phase 5 - Unit tests cho service

- [x] Test fallback global threshold khi token không có override.
- [x] Test dùng override threshold khi token có override.
- [x] Test will_trigger dựa trên effective threshold.
- [x] Test clear override trả token về global threshold.
- [x] Test prune xóa override khi token không còn trong active positions.
- [x] Test prune overrides và position_state được chạy đồng bộ cùng pass.
- [x] Test wake_event được set sau set override.
- [x] Test wake_event được set sau clear override.
- [x] Test sync failure path không prune nhầm override.
- [x] Test payload mới có đủ threshold_source, base_threshold_pct, has_override.

## Phase 6 - Panel test và manual E2E

Ghi chú: Nhóm mục này cần thao tác GUI trực tiếp nên đang để pending cho vòng verify thủ công.

- [ ] Verify expanded row hiển thị input, Set, Clear đúng token.
- [ ] Verify Set xong cycle kế tiếp hiển thị threshold dạng OVERRIDE.
- [ ] Verify OVERRIDE có style đỏ dễ nhận biết.
- [ ] Verify Clear xong row quay về global threshold.
- [ ] Verify đổi global target không ảnh hưởng token đang có override.
- [ ] Verify token biến mất thì override tự prune, không còn xuất hiện trên UI.
- [ ] Verify stale quote vẫn hiển thị effective threshold và trạng thái STALE đúng.
- [ ] Chạy kịch bản chuẩn: global 10 -> set 7.5 -> trigger theo 7.5 -> clear về 10.

## Phase 7 - Regression và hoàn tất

- [x] Chạy test scope execution + gui liên quan TP positions.
- [x] Chạy lint/type-check nếu pipeline yêu cầu.
- [x] Soát lại không có thay đổi ngoài phạm vi feature.
- [x] Cập nhật ghi chú vận hành ngắn trong docs nếu cần cho operator.
- [x] Chuẩn bị PR notes: phạm vi, rủi ro, test evidence, ảnh UI trước/sau.

## Không được làm

- [ ] Không thêm persistence cho override vào YAML, env, DB, hoặc file runtime bền vững.
- [ ] Không chuyển key override sang market hoặc outcome.
- [ ] Không đổi nghĩa của global tp_pos_target_pct.
- [ ] Không refactor lớn lifecycle TP engine ngoài phạm vi yêu cầu.

## Tiêu chí nghiệm thu cuối

- [ ] Tất cả checklist Phase 1 đến Phase 7 hoàn tất.
- [x] Không có regression ở global TP hiện tại.
- [ ] Hành vi live update ổn định khi engine chạy liên tục.
- [ ] Operator có thể nhận diện rõ token nào đang dùng OVERRIDE ngay trên bảng.
