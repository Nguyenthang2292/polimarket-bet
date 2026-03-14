# Phase 1 Foundation Todo

## Goal
Hoan thanh nen tang ky thuat cho bot (scaffold, config, DB core, event contract, SQS adapter) va xac nhan chay test xanh cho tung nhom.

## Tasks
- [x] Task 1: Tao scaffold co ban (`pyproject.toml`, `src/__init__.py`, `tests/__init__.py`) theo Python 3.12 + pytest setup. -> Verify: Mo file va xac nhan co `[project]`, dependencies, va `[tool.pytest.ini_options]`.
- [x] Task 2: Tao `src/config.py` voi `Settings`, `RiskProfile`, `SizingMode`, bien moi truong Polymarket/Grok/AWS/DB/SQS. -> Verify: Import `settings` thanh cong trong REPL/test (`python -c "from src.config import settings; print(settings.env)"`).
- [x] Task 3: Tao `tests/conftest.py` de set env an toan cho test (private key, api credentials, dry run). -> Verify: Chay `pytest tests/ -v` khong con loi missing env.
- [x] Task 4: Cai dependencies dev (`pip install -e ".[dev]"`) va xac nhan workspace san sang test. -> Verify: Lenh cai dat ket thuc khong error.
- [x] Task 5: Viet test DB truoc (`tests/db/test_models.py`) de kiem tra bang va cot can thiet. -> Verify: Chay test va thay fail ky vong do chua co `src.db`.
- [x] Task 6: Tao `src/db/models.py`, `src/db/engine.py`, `src/db/seed.py` voi 6 bang core + seed risk profiles. -> Verify: Chay `pytest tests/db/test_models.py -v` pass.
- [x] Task 7: Tao event schemas (`src/events/schemas.py`) cho 4 loai event va validator unit interval. -> Verify: Chay `pytest tests/events/test_schemas.py -v` pass.
- [x] Task 8: Tao SQS adapter (`src/messaging/sqs.py`) gom `SQSPublisher` va `SQSConsumer`. -> Verify: Chay `pytest tests/messaging/test_sqs.py -v` pass.
- [x] Task 9: Cap nhat cau truc thu muc va file init can thiet cho package import on dinh. -> Verify: `pytest tests/ -v` khong con `ModuleNotFoundError` o cac module Phase 1.
- [x] Task 10: Verification tong Phase 1 va dong goi commit. -> Verify: Chay `pytest tests/db tests/events tests/messaging -v` tat ca xanh, sau do commit voi message phu hop.

## Done When
- [x] Tat ca task Phase 1 da duoc danh dau hoan thanh.
- [x] Test cho DB, Events, Messaging deu pass.
- [x] Config va test environment on dinh, co the tiep tuc sang Phase 2.

## Notes
- Uu tien fail-fast/fail-closed cho thanh phan giao tiep ngoai trong cac phase sau.
- Khong dat plan trong `docs/`; file todo giu tai project root de dung quy tac skill.
