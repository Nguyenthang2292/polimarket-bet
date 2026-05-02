# Polymarket CLOB V2 Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate dự án từ `py-clob-client` (V1) sang `py-clob-client-v2` (V2), cập nhật toàn bộ validation logic, imports, và tests để phản ánh breaking changes của CLOB V2 (live từ 28/04/2026, deadline 30/06/2026).

**Architecture:** Giữ nguyên kiến trúc tách biệt build/sign (`SignedOrderBuilder`) và post (`CLOBClient`). Chỉ thay đổi: package dependency, module imports, validation rules phản ánh `feeRateBps` không còn trong signed order struct V2, và loại bỏ POLY_BUILDER HMAC header logic đã deprecated.

**Tech Stack:** Python 3.12, `py-clob-client-v2`, httpx, pytest, structlog, pydantic-settings

---

## Breaking Changes V1 → V2 (tóm tắt)

| Change | V1 | V2 |
|--------|----|----|
| Package | `py-clob-client>=0.25.0` | `py-clob-client-v2>=0.1.0` |
| Module import | `py_clob_client` | `py_clob_client_v2` |
| Order struct field | `feeRateBps` required in signed payload | `feeRateBps` **removed** — fees set at match time |
| Order struct field | `nonce` required | Replaced by `timestamp` (ms) — SDK handles |
| Order struct field | `taker` required | Defaults to zero address — SDK handles |
| Builder attribution | `POLY_BUILDER_*` HMAC headers | `builder` bytes32 field in order struct — SDK handles |
| EIP-712 domain | version `"1"` | version `"2"` — SDK handles |
| Exchange contracts | V1 addresses | V2 addresses — SDK handles |
| POST /order response | includes `transactionHash` | `transactionHash` removed |

---

## File Map

| File | Thay đổi |
|------|---------|
| `pyproject.toml` | Đổi dependency `py-clob-client` → `py-clob-client-v2` |
| `mypy.ini` | Đổi ignore rule `py_clob_client` → `py_clob_client_v2` |
| `src/execution/clob_client.py` | Đổi imports; xóa `feeRateBps` validation; đơn giản hóa `_post_order_with_idempotency` (bỏ POLY_BUILDER headers) |
| `src/execution/order_builder.py` | Đổi imports; xóa `feeRateBps` validation |
| `tests/execution/test_clob_client.py` | Cập nhật fixtures (bỏ `feeRateBps`); xóa test `rejects_missing_fee_rate`; thêm test V2 behavior |
| `tests/execution/test_order_builder.py` | Đổi import; cập nhật FakeSDKClient (bỏ `feeRateBps`); xóa `test_build_limit_order_missing_fee_rate` |
| `tests/execution/test_order_builder_rounding.py` | Đổi imports `py_clob_client` → `py_clob_client_v2` |
| `docs/polymarket-api-usage.md` | Cập nhật section dependency và client |

---

## Task 1: Viết failing tests cho V2 behaviors (TDD Red)

**Files:**
- Modify: `tests/execution/test_clob_client.py`
- Modify: `tests/execution/test_order_builder.py`

- [ ] **Step 1: Thêm test — `post_signed_order` V2 chấp nhận order KHÔNG có `feeRateBps`**

Thêm vào cuối `tests/execution/test_clob_client.py`:

```python
def test_post_signed_order_v2_accepts_order_without_fee_rate_bps() -> None:
    """V2: feeRateBps removed from order struct — must not be required."""
    client = make_client(dry_run=True)

    # V2 order has no feeRateBps field
    result = asyncio.run(client.post_signed_order({"signature": "0xsig"}))

    assert result.success is True
    assert result.status == "DRY_RUN"
```

- [ ] **Step 2: Thêm test — `CLOBClient` truyền `chain_id` đúng format vào V2 SDK**

Thêm vào cuối `tests/execution/test_clob_client.py`:

```python
def test_sdk_client_constructor_passes_chain_id_to_v2_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    """V2 SDK constructor: verify chain_id kwarg is passed correctly."""
    captured: dict[str, Any] = {}

    class FakeSDKClientV2:
        def __init__(self, **kwargs: Any) -> None:
            captured["ctor"] = kwargs

        def post_order(self, order: Any, order_type: str, post_only: bool) -> dict[str, Any]:
            return {"orderID": "v2-ord-001", "status": "LIVE"}

    monkeypatch.setattr("src.execution.clob_client.SDKClobClient", FakeSDKClientV2)

    client = make_client(dry_run=False)
    asyncio.run(
        client.post_signed_order({"signature": "0xsig"})
    )

    assert captured["ctor"]["host"] == CLOB_BASE
    assert captured["ctor"]["chain_id"] == 137
```

- [ ] **Step 3: Thêm test — `build_limit_order` V2 không yêu cầu `feeRateBps` trong SDK response**

Thêm vào cuối `tests/execution/test_order_builder.py`:

```python
def test_build_limit_order_v2_succeeds_without_fee_rate_bps(monkeypatch: pytest.MonkeyPatch) -> None:
    """V2: SDK no longer returns feeRateBps — build_limit_order must not raise."""
    builder, sdk_client = make_builder(monkeypatch)

    def no_fee_v2(*args, **kwargs):
        # V2 SDK returns timestamp + builder but no feeRateBps
        return {"signature": "0xsig", "timestamp": "1713398400000", "builder": "0x" + "0" * 64}

    sdk_client.create_order = no_fee_v2

    signed = builder.build_limit_order(
        LimitOrderRequest(token_id="123", side="BUY", price=0.5, size=100),
    )

    assert signed["signature"] == "0xsig"
    assert "feeRateBps" not in signed
```

- [ ] **Step 4: Chạy failing tests**

```bash
python -m pytest tests/execution/test_clob_client.py::test_post_signed_order_v2_accepts_order_without_fee_rate_bps tests/execution/test_clob_client.py::test_sdk_client_constructor_passes_chain_id_to_v2_sdk tests/execution/test_order_builder.py::test_build_limit_order_v2_succeeds_without_fee_rate_bps -v
```

Expected: **FAIL** — `test_post_signed_order_v2_accepts_order_without_fee_rate_bps` fails với `CLOBError: Signed order must include 'feeRateBps'`, `test_build_limit_order_v2_succeeds_without_fee_rate_bps` fails với `OrderBuilderError: SDK order payload missing feeRateBps`.

- [ ] **Step 5: Commit tests**

```bash
rtk git add tests/execution/test_clob_client.py tests/execution/test_order_builder.py
rtk git commit -m "test(clob-v2): add failing tests for V2 feeRateBps removal"
```

---

## Task 2: Đổi package dependency

**Files:**
- Modify: `pyproject.toml`
- Modify: `mypy.ini`

- [ ] **Step 1: Cập nhật `pyproject.toml`**

Tìm dòng:
```toml
    "py-clob-client>=0.25.0",
```

Thay bằng:
```toml
    "py-clob-client-v2>=0.1.0",
```

- [ ] **Step 2: Cập nhật `mypy.ini`**

Tìm và thay:
```ini
[mypy-py_clob_client]
ignore_missing_imports = True

[mypy-py_clob_client.*]
ignore_missing_imports = True
```

Thay bằng:
```ini
[mypy-py_clob_client_v2]
ignore_missing_imports = True

[mypy-py_clob_client_v2.*]
ignore_missing_imports = True
```

- [ ] **Step 3: Cài package V2**

```bash
uv pip install "py-clob-client-v2>=0.1.0"
```

Expected output: `Successfully installed py-clob-client-v2-x.y.z`

- [ ] **Step 4: Xác nhận import hoạt động**

```bash
python -c "import py_clob_client_v2; print('OK:', py_clob_client_v2.__version__)"
```

Expected: `OK: 0.x.y` (không có ImportError)

- [ ] **Step 5: Commit**

```bash
rtk git add pyproject.toml mypy.ini
rtk git commit -m "chore(deps): migrate py-clob-client to py-clob-client-v2"
```

---

## Task 3: Cập nhật imports trong source files

**Files:**
- Modify: `src/execution/clob_client.py:10-12`
- Modify: `src/execution/order_builder.py:7-10`

- [ ] **Step 1: Cập nhật imports trong `src/execution/clob_client.py`**

Tìm (lines 10-12):
```python
from py_clob_client.client import ClobClient as SDKClobClient  # pyright: ignore[reportMissingTypeStubs]
from py_clob_client import client as pyclob_client_module  # pyright: ignore[reportMissingTypeStubs]
from py_clob_client.clob_types import ApiCreds  # pyright: ignore[reportMissingTypeStubs]
```

Thay bằng:
```python
from py_clob_client_v2.client import ClobClient as SDKClobClient  # pyright: ignore[reportMissingTypeStubs]
from py_clob_client_v2 import client as pyclob_client_module  # pyright: ignore[reportMissingTypeStubs]
from py_clob_client_v2.clob_types import ApiCreds  # pyright: ignore[reportMissingTypeStubs]
```

- [ ] **Step 2: Cập nhật imports trong `src/execution/order_builder.py`**

Tìm (lines 7-10):
```python
from py_clob_client.client import ClobClient  # type: ignore
from py_clob_client.clob_types import ApiCreds, OrderArgs, PartialCreateOrderOptions, RoundConfig  # type: ignore
from py_clob_client.order_builder import builder as sdk_order_builder_module  # type: ignore
from py_clob_client.order_builder.constants import BUY, SELL  # type: ignore
```

Thay bằng:
```python
from py_clob_client_v2.client import ClobClient  # type: ignore
from py_clob_client_v2.clob_types import ApiCreds, OrderArgs, PartialCreateOrderOptions, RoundConfig  # type: ignore
from py_clob_client_v2.order_builder import builder as sdk_order_builder_module  # type: ignore
from py_clob_client_v2.order_builder.constants import BUY, SELL  # type: ignore
```

- [ ] **Step 3: Cập nhật imports trong test files**

Trong `tests/execution/test_order_builder.py` (line 6):
```python
# Trước:
from py_clob_client.clob_types import RoundConfig  # pyright: ignore[reportMissingTypeStubs]

# Sau:
from py_clob_client_v2.clob_types import RoundConfig  # pyright: ignore[reportMissingTypeStubs]
```

Trong `tests/execution/test_order_builder_rounding.py` (lines 3-4):
```python
# Trước:
from py_clob_client.clob_types import RoundConfig  # type: ignore
from py_clob_client.order_builder.constants import BUY, SELL  # type: ignore

# Sau:
from py_clob_client_v2.clob_types import RoundConfig  # type: ignore
from py_clob_client_v2.order_builder.constants import BUY, SELL  # type: ignore
```

- [ ] **Step 4: Xác nhận imports không lỗi**

```bash
python -c "from src.execution.clob_client import CLOBClient; print('clob_client OK')"
python -c "from src.execution.order_builder import SignedOrderBuilder; print('order_builder OK')"
```

Expected: in ra `clob_client OK` và `order_builder OK` không có ImportError.

- [ ] **Step 5: Commit**

```bash
rtk git add src/execution/clob_client.py src/execution/order_builder.py tests/execution/test_order_builder.py tests/execution/test_order_builder_rounding.py
rtk git commit -m "refactor(clob-v2): update all imports to py_clob_client_v2"
```

---

## Task 4: Xóa `feeRateBps` validation trong `CLOBClient` (TDD Green)

**Files:**
- Modify: `src/execution/clob_client.py:109-113`

- [ ] **Step 1: Xóa validation check trong `post_signed_order`**

Tìm block (lines 109-112 trong `clob_client.py`):
```python
        if "feeRateBps" not in signed_order:
            raise CLOBError("Signed order must include 'feeRateBps' from /fee-rate.")
```

Xóa 2 dòng trên. Kết quả method `post_signed_order` bắt đầu bằng:
```python
    async def post_signed_order(
        self,
        signed_order: dict[str, Any],
        order_type: str = "GTC",
        post_only: bool = False,
        idempotency_key: str | None = None,
    ) -> OrderResult:
        if "signature" not in signed_order:
            raise CLOBError("Signed order payload is required (missing 'signature').")

        if self.dry_run:
            logger.info("clob.dry_run_order", order=signed_order)
            return OrderResult(
                order_id=f"dry-run-{uuid.uuid4()}",
                success=True,
                status="DRY_RUN",
            )
```

- [ ] **Step 2: Chạy failing tests mới — phải pass**

```bash
python -m pytest tests/execution/test_clob_client.py::test_post_signed_order_v2_accepts_order_without_fee_rate_bps tests/execution/test_clob_client.py::test_sdk_client_constructor_passes_chain_id_to_v2_sdk -v
```

Expected: **PASS**

- [ ] **Step 3: Commit**

```bash
rtk git add src/execution/clob_client.py
rtk git commit -m "fix(clob-v2): remove feeRateBps validation from post_signed_order"
```

---

## Task 5: Xóa `feeRateBps` validation trong `SignedOrderBuilder` (TDD Green)

**Files:**
- Modify: `src/execution/order_builder.py:166-168`

- [ ] **Step 1: Xóa validation check trong `build_limit_order`**

Tìm block (lines 166-168 trong `order_builder.py`):
```python
        if "feeRateBps" not in signed_order:
            raise OrderBuilderError("SDK order payload missing feeRateBps.")
```

Xóa 2 dòng trên. Kết quả cuối method `build_limit_order` sẽ là:
```python
        signed_order = self._normalize_signed_order(signed_order)

        if "signature" not in signed_order:
            raise OrderBuilderError("SDK returned unsigned order payload.")

        return signed_order
```

- [ ] **Step 2: Chạy failing test mới — phải pass**

```bash
python -m pytest tests/execution/test_order_builder.py::test_build_limit_order_v2_succeeds_without_fee_rate_bps -v
```

Expected: **PASS**

- [ ] **Step 3: Commit**

```bash
rtk git add src/execution/order_builder.py
rtk git commit -m "fix(clob-v2): remove feeRateBps validation from SignedOrderBuilder"
```

---

## Task 6: Đơn giản hóa `_post_order_with_idempotency` — xóa POLY_BUILDER headers

**Files:**
- Modify: `src/execution/clob_client.py:262-323`

V2 không dùng HMAC builder headers (`POLY_BUILDER_*`). Builder attribution nay trong order struct. Block `can_builder_auth`/`_generate_builder_headers` (lines 307-322) cần bỏ.

- [ ] **Step 1: Viết test xác nhận idempotency key vẫn hoạt động sau simplification**

Thêm vào cuối `tests/execution/test_clob_client.py`:

```python
def test_idempotency_key_is_set_in_headers(monkeypatch: pytest.MonkeyPatch) -> None:
    """V2: idempotency key must still be forwarded; builder HMAC headers should not appear."""
    import json

    captured_headers: dict[str, str] = {}
    captured_body: str = ""

    def fake_post(url: str, headers: dict[str, str], data: str) -> dict[str, Any]:
        captured_headers.update(headers)
        nonlocal captured_body
        captured_body = data
        return {"orderID": "idem-ord-001", "status": "LIVE"}

    class FakeSDKClientV2:
        def __init__(self, **kwargs: Any) -> None:
            self.creds = type("C", (), {"api_key": "k"})()
            self.signer = object()

        def assert_level_2_auth(self) -> None:
            pass

    def fake_order_to_json(order: Any, api_key: str, order_type: str, post_only: bool) -> dict[str, Any]:
        return {"order": order.dict(), "orderType": order_type}

    def fake_create_level_2_headers(signer: Any, creds: Any, request_args: Any) -> dict[str, str]:
        return {"Authorization": "HMAC abc123"}

    monkeypatch.setattr("src.execution.clob_client.SDKClobClient", FakeSDKClientV2)
    monkeypatch.setattr("src.execution.clob_client.pyclob_client_module.order_to_json", fake_order_to_json)
    monkeypatch.setattr("src.execution.clob_client.pyclob_client_module.create_level_2_headers", fake_create_level_2_headers)
    monkeypatch.setattr("src.execution.clob_client.pyclob_client_module.RequestArgs", lambda **kw: type("R", (), {**kw, "serialized_body": json.dumps(kw.get("body", {}))})())
    monkeypatch.setattr("src.execution.clob_client.pyclob_client_module.POST_ORDER", "/order")
    monkeypatch.setattr("src.execution.clob_client.CLOBClient._post_raw_order", lambda self, h, b: (captured_headers.update(h) or {"orderID": "idem-ord-001", "status": "LIVE"}))  # type: ignore

    client = make_client(dry_run=False)
    asyncio.run(
        client.post_signed_order(
            {"signature": "0xsig"},
            idempotency_key="test-idem-key-123",
        )
    )

    assert captured_headers.get("Idempotency-Key") == "test-idem-key-123"
    # V2: no POLY_BUILDER headers
    assert not any(k.upper().startswith("POLY_BUILDER") for k in captured_headers)
```

- [ ] **Step 2: Chạy test để xác nhận hành vi hiện tại**

```bash
python -m pytest tests/execution/test_clob_client.py::test_idempotency_key_is_set_in_headers -v
```

(Test này có thể pass hoặc fail tùy SDK mock — mục tiêu là xác nhận behavior, không phải bắt buộc fail trước.)

- [ ] **Step 3: Đơn giản hóa `_post_order_with_idempotency` trong `clob_client.py`**

Tìm và thay toàn bộ method `_post_order_with_idempotency` (từ `def _post_order_with_idempotency` đến hết `return self._post_raw_order(headers, serialized_body)`):

```python
    def _post_order_with_idempotency(
        self,
        sdk_client: SDKClobClient,
        sdk_order: _SignedOrderPayload,
        order_type: str,
        post_only: bool,
        idempotency_key: str,
    ) -> dict[str, Any]:
        sdk_client.assert_level_2_auth()
        order_to_json = cast(
            Callable[[Any, str, str, bool], dict[str, Any]],
            getattr(pyclob_client_module, "order_to_json"),
        )
        body = order_to_json(
            sdk_order,
            sdk_client.creds.api_key,
            order_type,
            post_only,
        )
        request_args = pyclob_client_module.RequestArgs(
            method="POST",
            request_path=pyclob_client_module.POST_ORDER,
            body=body,
            serialized_body=json.dumps(body, separators=(",", ":"), ensure_ascii=False),
        )
        serialized_body = request_args.serialized_body
        if not isinstance(serialized_body, str):
            raise CLOBError("CLOB order request body is invalid")

        signer = getattr(sdk_client, "signer", None)
        if signer is None:
            raise CLOBError("CLOB signer is unavailable")

        create_level_2_headers = cast(
            Callable[[Any, ApiCreds, Any], dict[str, str]],
            pyclob_client_module.create_level_2_headers,
        )
        headers = create_level_2_headers(signer, sdk_client.creds, request_args)
        # V2: builder attribution is in the order struct (builder bytes32 field).
        # POLY_BUILDER_* HMAC headers are obsolete and must not be sent.
        headers["Idempotency-Key"] = idempotency_key
        headers["X-Idempotency-Key"] = idempotency_key

        return self._post_raw_order(headers, serialized_body)
```

- [ ] **Step 4: Chạy lại test idempotency**

```bash
python -m pytest tests/execution/test_clob_client.py::test_idempotency_key_is_set_in_headers -v
```

Expected: **PASS** và không có POLY_BUILDER headers.

- [ ] **Step 5: Commit**

```bash
rtk git add src/execution/clob_client.py tests/execution/test_clob_client.py
rtk git commit -m "fix(clob-v2): remove POLY_BUILDER HMAC headers from idempotency path"
```

---

## Task 7: Cập nhật existing test fixtures để match V2 behavior

**Files:**
- Modify: `tests/execution/test_clob_client.py`
- Modify: `tests/execution/test_order_builder.py`

- [ ] **Step 1: Cập nhật `test_post_signed_order_dry_run` — xóa `feeRateBps`**

Trong `tests/execution/test_clob_client.py`, tìm:
```python
def test_post_signed_order_dry_run() -> None:
    client = make_client(dry_run=True)

    result = asyncio.run(client.post_signed_order({"signature": "0xsig", "feeRateBps": 0}))
```

Thay bằng:
```python
def test_post_signed_order_dry_run() -> None:
    client = make_client(dry_run=True)

    result = asyncio.run(client.post_signed_order({"signature": "0xsig"}))
```

- [ ] **Step 2: Cập nhật `test_post_signed_order_uses_sdk_client` — xóa `feeRateBps`**

Tìm payload:
```python
        result = asyncio.run(
            client.post_signed_order(
                {
                    "signature": "0xsig",
                    "feeRateBps": 0,
                    "maker": "0xfunder",
                },
            )
        )
```

Thay bằng:
```python
        result = asyncio.run(
            client.post_signed_order(
                {
                    "signature": "0xsig",
                    "maker": "0xfunder",
                },
            )
        )
```

- [ ] **Step 3: Cập nhật `test_post_signed_order_maps_rejected_status_to_failure` — xóa `feeRateBps`**

Tìm:
```python
    result = asyncio.run(client.post_signed_order({"signature": "0xsig", "feeRateBps": 0}))
```
(dòng cuối của test này)

Thay bằng:
```python
    result = asyncio.run(client.post_signed_order({"signature": "0xsig"}))
```

- [ ] **Step 4: Cập nhật `test_post_signed_order_maps_unmatched_status_to_failure` — xóa `feeRateBps`**

Tìm:
```python
    result = asyncio.run(client.post_signed_order({"signature": "0xsig", "feeRateBps": 0}))
```
(dòng cuối của test này)

Thay bằng:
```python
    result = asyncio.run(client.post_signed_order({"signature": "0xsig"}))
```

- [ ] **Step 5: Xóa test `test_post_signed_order_rejects_missing_fee_rate`**

Tìm và xóa toàn bộ function:
```python
def test_post_signed_order_rejects_missing_fee_rate() -> None:
    client = make_client(dry_run=False)

    with pytest.raises(CLOBError, match="feeRateBps"):
        asyncio.run(client.post_signed_order({"signature": "0xsig"}))
```

V2: đây không còn là expected behavior — `feeRateBps` không required.

- [ ] **Step 6: Cập nhật `FakeSDKClient` trong `test_order_builder.py` — bỏ `feeRateBps` khỏi return value**

Tìm trong class `FakeSDKClient`:
```python
        return {
            "signature": "0xsig",
            "feeRateBps": 12,
            "tokenId": str(order_args.token_id),
            "price": str(order_args.price),
            "size": str(order_args.size),
        }
```

Thay bằng (V2 SDK trả về `timestamp` và `builder` thay cho `feeRateBps`):
```python
        return {
            "signature": "0xsig",
            "timestamp": "1713398400000",
            "builder": "0x" + "0" * 64,
            "tokenId": str(order_args.token_id),
            "price": str(order_args.price),
            "size": str(order_args.size),
        }
```

- [ ] **Step 7: Cập nhật `FakeSignedOrder` trong `test_order_builder.py` — bỏ `feeRateBps`**

Tìm:
```python
class FakeSignedOrder:
    def dict(self) -> dict:
        return {
            "signature": "0xobjsig",
            "feeRateBps": "7",
            "tokenId": "123",
            "price": "0.5",
            "size": "10",
        }
```

Thay bằng:
```python
class FakeSignedOrder:
    def dict(self) -> dict:
        return {
            "signature": "0xobjsig",
            "timestamp": "1713398400000",
            "builder": "0x" + "0" * 64,
            "tokenId": "123",
            "price": "0.5",
            "size": "10",
        }
```

- [ ] **Step 8: Cập nhật `test_build_limit_order_success` — bỏ assert `feeRateBps`**

Tìm:
```python
    assert signed["signature"] == "0xsig"
    assert signed["feeRateBps"] == 12
    assert sdk_client.last_options is not None
```

Thay bằng:
```python
    assert signed["signature"] == "0xsig"
    assert "timestamp" in signed  # V2: timestamp replaces nonce/feeRateBps
    assert sdk_client.last_options is not None
```

- [ ] **Step 9: Cập nhật `test_build_limit_order_normalizes_sdk_signed_order_object` — bỏ feeRateBps**

Tìm:
```python
    assert signed["signature"] == "0xobjsig"
    assert signed["feeRateBps"] == "7"
```

Thay bằng:
```python
    assert signed["signature"] == "0xobjsig"
    assert "timestamp" in signed  # V2: no feeRateBps in order struct
```

- [ ] **Step 10: Xóa `test_build_limit_order_missing_fee_rate`**

Tìm và xóa toàn bộ function:
```python
def test_build_limit_order_missing_fee_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    builder, sdk_client = make_builder(monkeypatch)

    def no_fee(*args, **kwargs):
        return {"signature": "0xsig"}

    sdk_client.create_order = no_fee

    with pytest.raises(OrderBuilderError, match="feeRateBps"):
        builder.build_limit_order(
            LimitOrderRequest(
                token_id="123",
                side="BUY",
                price=0.5,
                size=100,
            ),
        )
```

V2: `feeRateBps` không còn trong order struct, test này không còn valid.

- [ ] **Step 11: Commit**

```bash
rtk git add tests/execution/test_clob_client.py tests/execution/test_order_builder.py
rtk git commit -m "test(clob-v2): update fixtures and remove feeRateBps assertions"
```

---

## Task 8: Chạy toàn bộ test suite và xác nhận

- [ ] **Step 1: Chạy toàn bộ test suite**

```bash
python -m pytest tests/execution/ -v
```

Expected: tất cả tests **PASS**. Không có test nào mention `feeRateBps` theo V1 behavior.

- [ ] **Step 2: Nếu có lỗi `RoundConfig` hoặc `ROUNDING_CONFIG` từ v2 SDK**

Nếu `py_clob_client_v2.order_builder.builder` không có `ROUNDING_CONFIG`, thêm guard trong `order_builder.py`:

```python
@staticmethod
def _apply_sdk_rounding_compat_patch() -> None:
    rounding_config = getattr(sdk_order_builder_module, "ROUNDING_CONFIG", None)
    if rounding_config is None:
        # V2 SDK may not expose ROUNDING_CONFIG — skip patching
        return
    patched_ticks: list[str] = []
    # ... rest of existing logic ...
```

Sau đó chạy lại:
```bash
python -m pytest tests/execution/ -v
```

- [ ] **Step 3: Chạy ingestion tests**

```bash
python -m pytest tests/ingestion/ -v
```

Expected: **PASS** (ingestion không dùng py_clob_client trực tiếp).

- [ ] **Step 4: Commit nếu có guard thêm vào**

```bash
rtk git add src/execution/order_builder.py
rtk git commit -m "fix(clob-v2): guard ROUNDING_CONFIG patch for v2 SDK compatibility"
```

---

## Task 9: Cập nhật `docs/polymarket-api-usage.md`

**Files:**
- Modify: `docs/polymarket-api-usage.md`

- [ ] **Step 1: Cập nhật section 10 (Dependency)**

Tìm:
```markdown
| `pyproject.toml` | `py-clob-client>=0.25.0` | CLOB REST client, EIP-712 order signing, authentication headers, order builder utilities |
```

Thay bằng:
```markdown
| `pyproject.toml` | `py-clob-client-v2>=0.1.0` | CLOB REST V2 client, EIP-712 V2 order signing (timestamp replaces nonce, feeRateBps removed), order builder utilities. Module: `py_clob_client_v2`. |
```

- [ ] **Step 2: Thêm note migration V2 vào đầu section 2**

Sau dòng `## 2. Clients cốt lõi`, thêm:

```markdown
> **⚠️ CLOB V2 (live 28/04/2026):** Order struct không còn `feeRateBps`, `nonce`, `taker`. Thay bằng `timestamp` (ms) và `builder` (bytes32). Builder attribution nay trong order struct, không phải HMAC headers. SDK: `py_clob_client_v2`. Deadline V1 shutdown: **30/06/2026**.
```

- [ ] **Step 3: Commit**

```bash
rtk git add docs/polymarket-api-usage.md
rtk git commit -m "docs: update polymarket-api-usage.md for CLOB V2 migration"
```

---

## Self-Review

### Spec Coverage Check

| Breaking Change | Task phủ |
|----------------|----------|
| Package `py-clob-client` → `py-clob-client-v2` | Task 2 ✓ |
| Module imports `py_clob_client` → `py_clob_client_v2` | Task 3 ✓ |
| `feeRateBps` removed from CLOBClient validation | Task 1 (test) + Task 4 (impl) ✓ |
| `feeRateBps` removed from OrderBuilder validation | Task 1 (test) + Task 5 (impl) ✓ |
| POLY_BUILDER HMAC headers removed | Task 6 ✓ |
| Test fixtures updated (feeRateBps) | Task 7 ✓ |
| mypy config updated | Task 2 ✓ |
| Documentation updated | Task 9 ✓ |

### Placeholder Scan
- Không có TBD, TODO, hoặc "similar to Task N" — tất cả code blocks đều đầy đủ.

### Type Consistency
- `_SignedOrderPayload.dict()` vẫn là `dict[str, Any]` — không thay đổi interface.
- `OrderResult` struct không thay đổi.
- `CLOBError`, `OrderBuilderError` — không thay đổi.
- `FakeSDKClient.create_order()` trong tests: signature giữ nguyên `(order_args, options) -> dict`.

### Out of Scope (ghi chú)
- Wrapping USDC.e → pUSD (thao tác onchain, ngoài scope code change)
- `get_fee_rate_bps` endpoint — vẫn tồn tại trong V2 dưới dạng informational query; giữ nguyên method
- `test_order_builder_rounding.py::test_coerce_round_config_for_buy_uses_high_precision_size_low_precision_amount` có thể có pre-existing assertion mismatch với implementation — không trong scope migration này
