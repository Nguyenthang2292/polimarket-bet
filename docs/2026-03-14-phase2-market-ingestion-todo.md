# Phase 2 Market Ingestion Todo

## Goal
Xay dung service ingestion lay market the thao tu Polymarket, chuan hoa du lieu thanh event, va day vao SQS on dinh.

## Tasks
- [x] Task 1: Tao test fail truoc cho Polymarket client trong tests/ingestion/test_polymarket_client.py (success, HTTP error, filter non-sports). -> Verify: Chay pytest tests/ingestion/test_polymarket_client.py -v va thay fail do chua co module.
- [x] Task 2: Tao src/ingestion/polymarket_client.py voi PolymarketClient, PolymarketAPIError, SPORTS_TAGS, fetch_sports_markets(). -> Verify: Import module thanh cong va test khong con ModuleNotFoundError.
- [x] Task 3: Implement parse market payload thanh MarketCandidateEvent (token ids, spread, liquidity, volume, resolve time, implied_prob_yes). -> Verify: Test case success pass, market_id va sport dung gia tri ky vong.
- [x] Task 4: Them fail-closed HTTP handling (status != 200 raise PolymarketAPIError). -> Verify: Test HTTP error pass va bao dung exception.
- [x] Task 5: Them logic filter chi nhan market the thao dua theo tags. -> Verify: Test filter non-sports pass, so luong market dung nhu ky vong.
- [x] Task 6: Tao src/ingestion/worker.py voi run_ingestion_cycle(publisher) va main loop 5 phut. -> Verify: Co the run import function va dry-run 1 cycle voi mock publisher.
- [x] Task 7: Bo sung test worker trong tests/ingestion/test_worker.py (publish count, api error tra 0, khong crash). -> Verify: Chay pytest tests/ingestion/test_worker.py -v pass.
- [x] Task 8: Verification tong Phase 2 va chuan bi commit. -> Verify: Chay pytest tests/ingestion -v tat ca xanh, sau do commit voi message phu hop cho ingestion phase.

## Done When
- [x] Polymarket client va worker da duoc tao day du trong src/ingestion.
- [x] Tat ca test ingestion pass on dinh.
- [x] Ingestion cycle co the publish event len SQS adapter va xu ly loi theo fail-closed.

## Notes
- Uu tien parse an toan: market loi du lieu phai bi skip va log warning, khong lam dung ca cycle.
- Khong dat file plan trong docs; file to-do nam tai project root theo quy tac SKILL.
