# BTCA Runtime Guardrail Verification

Date: 2026-04-13

## Scope

Verify runtime guardrail requirements from `docs/2026-04-13-btca-domain-refactor-implementation-todo.md`:

- error burst does not create worker spawn leak
- branch-level runtime handler error does not crash full tick loop
- diagnostic logs keep enough context for troubleshooting

## Evidence

Command:

```powershell
rtk "d:/NGUYEN QUANG THANG/polimarket-bet/.venv/Scripts/python.exe" -m pytest tests/gui/test_btc_auto_runtime_mixin.py tests/gui/test_btc_auto_panel.py -q
```

Result:

- `27 passed`

Key checks covered:

- `tests/gui/test_btc_auto_runtime_mixin.py::test_run_loop_error_burst_backoff_and_no_spawn_leak`
  - validates exponential bounded backoff sequence `1.0 -> 2.0 -> 4.0`
  - verifies no worker thread respawn side effect under repeated errors
- `tests/gui/test_btc_auto_runtime_mixin.py::test_runtime_event_branch_error_is_isolated_with_diagnostic_log`
  - validates branch exception is isolated in runtime event handler
  - validates diagnostic log includes event type and error detail
- `tests/gui/test_btc_auto_panel.py::test_worker_start_stop_idempotent`
  - verifies worker lifecycle remains idempotent (`_start_worker` / `_stop_worker`)

## Conclusion

- Runtime guardrail checklist passes with test-backed evidence.
