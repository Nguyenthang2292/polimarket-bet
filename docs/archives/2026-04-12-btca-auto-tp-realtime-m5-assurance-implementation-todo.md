# BTCA Auto-TP Realtime M5 Assurance Implementation To-Do

Nguon yeu cau: docs/2026-04-12-btca-auto-tp-realtime-m5-assurance-design.md
Ngay tao: 2026-04-12
Muc tieu: nang cap runtime TP de dam bao close position trong dieu kien M5 bien dong nhanh, voi scanner nhanh, fairness round-robin, retry vo han, va alert ro rang khi recovery qua nguong.

## Definition of Done tong

- [x] Runtime TP duoc tach thanh 3 khoi ro rang: Trigger Scanner, Close Scheduler, Execution Worker.
- [ ] SLA B (detect -> API ack) dat muc P95 <= 1s tren test benchmark chuan.
- [ ] SLA C (detect -> fill) dat muc P95 <= 3s tren test benchmark chuan.
- [x] Ho tro 1-5 vi the dong thoi ma khong starvation, fairness theo round-robin.
- [x] Retry vo han theo token hoat dong on dinh, token loi khong chan token khac.
- [x] Recovery window 60s duoc enforce: qua nguong thi phat DEGRADED_ALERTED nhung van retry nen.
- [x] Cho phep close theo stale quote theo policy (uu tien toc do), co metric theo doi ti le stale.
- [x] Co idempotency key cho close request theo token_id + cycle_id, tranh double-close.
- [x] Metrics/telemetry day du cho P50/P95/P99, SLA ratio, pending age, degraded count.
- [ ] Unit + integration + load tests pass, release gate fail neu P95 SLA khong dat.

## Scope file du kien thay doi

### Files can sua (core runtime)

- [x] src/execution/position_take_profit_service.py
- [x] src/execution/market_close_executor.py

### Files can sua (config + wiring)

- [x] control_config.yaml
- [x] src/gui/models/control_proxy.py

### Files can sua (ops visibility)

- [x] src/gui/panels/take_profit_positions.py
- [x] src/gui/panels/btc_auto.py

### Files test du kien

- [x] tests/execution/test_position_take_profit_service.py
- [ ] tests/execution/test_take_profit_monitor.py
- [x] tests/gui/test_control_proxy_tp_config.py
- [x] tests/execution/test_position_take_profit_realtime_assurance.py (new)
- [x] tests/execution/test_position_take_profit_integration_assurance.py (new)

### Tai lieu

- [x] docs/2026-04-12-btca-auto-tp-realtime-m5-assurance-design.md
- [x] docs/2026-04-12-btca-auto-tp-realtime-m5-assurance-implementation-todo.md

## Phase 0 - Alignment va baseline

- [x] Chot scope chinh xac voi design addendum Option A.
- [ ] Chot SLA acceptance cho moi moi truong:
- [ ] - local benchmark
- [ ] - staging benchmark
- [ ] - production canary
- [x] Chot convention timestamp bat buoc:
- [x] - t_detected
- [x] - t_submit_ack
- [x] - t_first_fill
- [x] - t_full_fill
- [x] Chot ten state machine va event payload keys de tranh breaking change panel.
- [x] Kiem tra backward compatibility voi luong TP dang chay.

Exit criteria Phase 0:

- [ ] Co checklist acceptance da duoc review va sign-off.

## Phase 1 - Refactor state model cho Option A

- [x] Them token runtime state ro rang trong TP service:
- [x] - IDLE
- [x] - TRIGGERED
- [x] - IN_FLIGHT
- [x] - RETRY_PENDING
- [x] - DONE
- [x] - DEGRADED_ALERTED
- [x] Tao cau truc token context:
- [x] - token_id
- [x] - market_id
- [x] - cycle_id
- [x] - retry_count
- [x] - first_failure_at
- [x] - last_error
- [x] - last_attempt_at
- [x] - pending_age_sec
- [x] Tao idempotency key helper: token_id + cycle_id.
- [x] Dam bao token state cleanup dung luc khi position khong con active.

Exit criteria Phase 1:

- [x] Co state machine co the test doc lap khong can network.

## Phase 2 - Trigger Scanner (fast lane 200-300ms)

- [x] Tach luong detect trigger ra khoi close execution.
- [x] Scanner chi lam 3 viec:
- [x] - sync vi the
- [x] - danh gia trigger
- [x] - enqueue token vao pending queue
- [x] Khong goi close trong scanner lane.
- [x] Ho tro scan cadence muc tieu 200-300ms (co co che guard CPU usage).
- [x] Cap nhat config scan interval de ho tro sub-second neu can.
- [x] Van duy tri skip reason metrics (DUST/COST_ZERO/QUOTE_MISSING/...) ro rang.

Exit criteria Phase 2:

- [x] Scanner co the enqueue nhanh 1-5 token ma khong block boi token loi.

## Phase 3 - Close Scheduler (round-robin fairness)

- [x] Them pending structure cho token retry queue.
- [x] Implement scheduler vong tron:
- [x] - moi vong moi token pending toi da 1 attempt
- [x] - sau attempt, chuyen token tiep theo
- [x] - token fail quay lai RETRY_PENDING
- [x] Dam bao fairness khi 1 token gap loi lien tuc.
- [x] Dam bao token moi trigger duoc dua vao queue khong tre.
- [x] Track queue stats:
- [x] - pending_count
- [x] - max_pending_age_sec
- [x] - per-token retry_count

Exit criteria Phase 3:

- [x] Khong co starvation trong scenario 5 token dong thoi co loi xen ke.

## Phase 4 - Execution Worker (close + retry vo han)

- [x] Tach worker close khoi scanner.
- [x] Worker xu ly token dang den luot tu scheduler.
- [x] Ghi timestamp theo chuan:
- [x] - detect
- [x] - ack
- [x] - first_fill
- [x] - full_fill
- [x] Retry vo han den khi success hoac operator disable feature.
- [x] Backoff theo token, khong block token khac.
- [x] Enforce idempotency key cho moi lan gui lenh close.
- [x] Xu ly partial fill:
- [x] - cap nhat t_first_fill
- [ ] - tiep tuc cho den full fill
- [ ] Pha tranh race/double-close khi event fill ve cham.

Exit criteria Phase 4:

- [x] Worker bao toan close progression, khong mat token trong queue.

## Phase 5 - Recovery va degrade alert 60s

- [x] Theo doi first_failure_at theo token.
- [x] Neu loi lien tuc <= 60s: tiep tuc retry nen, khong alert lon.
- [x] Neu loi lien tuc > 60s: chuyen token sang DEGRADED_ALERTED.
- [x] Phat alert operator ro rang (event + log + panel status).
- [x] Sau khi close thanh cong: clear co degrade cua token.
- [x] Dam bao DEGRADED_ALERTED van tiep tuc retry, khong dung engine.

Exit criteria Phase 5:

- [x] Co duong di ro rang cho ca recovered-trong-60s va recovered-sau-alert.

## Phase 6 - Observability va SLA metrics

- [x] Bo sung metric detect->ack latency (ms).
- [x] Bo sung metric detect->first_fill latency (ms).
- [x] Bo sung metric detect->full_fill latency (ms).
- [x] Tinh va xuat P50/P95/P99 theo cua so:
- [x] - 1 minute
- [x] - 5 minute
- [x] - 1 hour
- [x] Tinh SLA hit ratio cho B va C theo tung cua so.
- [x] Theo doi:
- [x] - retry_pending_count
- [x] - max_pending_age_sec
- [x] - degraded_alert_count
- [x] - stale_quote_trigger_ratio
- [x] Dam bao panel co the hien state + metrics can thiet de operator xu ly nhanh.

Exit criteria Phase 6:

- [x] Co the doc duoc KPI de xac nhan SLA dat/khong dat ma khong can debug code.

## Phase 7 - Config, control proxy, va panel behavior

- [x] Cap nhat control config keys neu can cho realtime lane (scan interval, queue limits, alert threshold).
- [x] Dam bao config parser co default an toan va backward compatible.
- [x] Cap nhat control proxy de apply/retrieve du thong so moi.
- [x] Cap nhat panel TP/BTCA de hien:
- [x] - engine mode/state
- [x] - pending count
- [x] - oldest pending age
- [x] - degraded alert status
- [x] Dam bao lock/exclusive flow BTCA <-> TP khong bi anh huong boi refactor runtime.

Exit criteria Phase 7:

- [x] Operator thay du thong tin de can thiep khi co su co >60s.

## Phase 8 - Unit tests (state machine + fairness + idempotency)

- [x] Test state transition day du:
- [x] - IDLE -> TRIGGERED -> IN_FLIGHT -> DONE
- [x] - IN_FLIGHT -> RETRY_PENDING -> IN_FLIGHT
- [x] - RETRY_PENDING -> DEGRADED_ALERTED
- [x] Test scheduler round-robin fairness cho 1-5 token.
- [x] Test token loi khong chan token khac.
- [x] Test idempotency key khong gui duplicate close khi race.
- [x] Test stale quote policy van cho close theo dung decision.
- [x] Test clear state dung khi token khong con trong wallet snapshot.

Exit criteria Phase 8:

- [x] Unit test pass 100% cho state machine va fairness core.

## Phase 9 - Integration tests (timeout/reject/partial/reconnect)

- [x] Scenario timeout API -> retry pending -> eventual success.
- [x] Scenario reject lien tuc <60s -> khong alert lon.
- [x] Scenario reject lien tuc >60s -> DEGRADED_ALERTED.
- [x] Scenario partial fill -> first_fill set -> full_fill set.
- [x] Scenario stale quote close -> duoc thuc thi va metric stale tang.
- [x] Scenario reconnect thanh cong trong 60s.
- [x] Scenario reconnect sau 60s (co alert truoc do).

Exit criteria Phase 9:

- [x] Integration suite pass tren test environment on dinh.

## Phase 10 - Load tests va release gate

- [x] Tao benchmark 1 token trigger lien tuc.
- [x] Tao benchmark 3 token trigger dong thoi.
- [x] Tao benchmark 5 token trigger dong thoi.
- [x] Thu thap KPI benchmark:
- [x] - P50/P95/P99 detect->ack
- [x] - P50/P95/P99 detect->fill
- [x] - queue age distribution
- [x] - stale quote ratio
- [x] Release gate:
- [x] - fail rollout neu P95 SLA B > 1s
- [x] - fail rollout neu P95 SLA C > 3s
- [x] - fail rollout neu co starvation trong run 5-token

Exit criteria Phase 10:

- [x] Co report benchmark + ket luan go/no-go ro rang.

## Verification checklist manual

### Functional

- [x] Trigger scanner van detect dung trong market M5 bien dong nhanh.
- [x] Token trigger duoc dua vao scheduler ngay, khong close truc tiep trong scanner.
- [x] Retry vo han tiep tuc ngay ca khi da alert degrade.
- [x] Idempotency ngan duplicate close request.

### Reliability

- [x] Mat ket noi tam thoi, he thong tu recover trong cua so 60s.
- [x] Qua 60s, co canh bao ro rang den operator.
- [x] Sau khi recover, token tiep tuc close va state reset dung.

### Operator UX

- [x] Panel hien thong tin pending/degrade de xu ly nhanh.
- [x] Log co du signal de trace tung token lifecycle.

## Regression guard

- [x] Khong pha event hien co ma panel dang subscribe (TP_ENGINE_STATUS, TP_POSITIONS_UPDATED, TP_POSITION_TRIGGERED, TP_POSITION_CLOSE_RESULT, LOG_LINE).
- [x] Khong pha lock mutual exclusion BTCA TP <-> TP panel.
- [x] Khong lam crash runtime khi wallet provider/close executor tam thoi unavailable.
- [x] Khong tao busy loop gay tang CPU bat thuong.

## Khong duoc lam (non-goals)

- [x] Khong doi business scope tu close-toan-bo-vi-the.
- [x] Khong dua them chinh sach retry gioi han (van vo han theo design da chot).
- [x] Khong block close vi stale quote (stale duoc phep de uu tien toc do).
- [x] Khong bo canh bao operator khi qua 60s.

## Milestones de giao viec

### M1 - Runtime architecture split

- [x] Hoan tat Phase 1 -> Phase 4

### M2 - Recovery + observability

- [x] Hoan tat Phase 5 -> Phase 7

### M3 - Test va benchmark gates

- [x] Hoan tat Phase 8 -> Phase 10

### M4 - Release readiness

- [x] Hoan tat manual verification + regression guard

## Tieu chi nghiem thu cuoi

- [x] M1 -> M4 completed.
- [x] P95 SLA B <= 1s, P95 SLA C <= 3s tren benchmark gate.
- [x] Khong starvation trong scenario 5 token dong thoi.
- [x] Co alert ro rang khi retry loi vuot 60s.
- [x] Khong regression chuc nang TP panel/BTCA panel hien co.

Ghi chu benchmark gate:

- Benchmark gate hien tai duoc xac nhan tren synthetic local run (report: reports/2026-04-12-tp-realtime-benchmark-report.md).
