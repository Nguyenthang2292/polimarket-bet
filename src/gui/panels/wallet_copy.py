# pyright: reportAttributeAccessIssue=false, reportUnknownMemberType=false
from __future__ import annotations

from collections import deque
from pathlib import Path
from time import monotonic
from typing import Any

from src.gui.event_bus import AppEventBus
from src.gui.panels.base import BasePanel
from src.gui.panels.wallet_copy_parts.wallet_copy_runtime_mixin import WalletCopyRuntimeMixin
from src.gui.panels.wallet_copy_parts.wallet_copy_table_models import WalletCopyTableState
from src.gui.panels.wallet_copy_parts.wallet_copy_ui_mixin import WalletCopyUIMixin

_LOG_LIMIT = 400


class WalletCopyPanel(WalletCopyUIMixin, WalletCopyRuntimeMixin, BasePanel):
    """Thin panel class — delegates to WalletCopyUIMixin and WalletCopyRuntimeMixin."""

    def __init__(
        self,
        bus: AppEventBus,
        *,
        controller: Any,
        control_config_path: Path | None = None,
        config_path: Path | None = None,
    ) -> None:
        super().__init__(bus, tag="panel_wallet_copy")
        self._controller = controller
        self._config_path = control_config_path or config_path or Path("control_config.yaml")

        # In-memory state
        self._wc_status: str = "DISABLED"
        self._wc_status_reason: str = ""
        self._wc_wallets: list[dict[str, Any]] = []
        self._wc_positions: list[dict[str, Any]] = []
        self._wc_logs: deque[tuple[str, str, tuple[int, int, int]]] = deque(maxlen=_LOG_LIMIT)
        self._wc_log_filter: str = "INFO"
        self._wc_btn_locked: bool = False
        self._subscriptions_bound: bool = False
        self._wc_wallets_state = WalletCopyTableState(page=1, page_size=50, preset="all")
        self._wc_positions_state = WalletCopyTableState(page=1, page_size=50, preset="all")
        self._wc_wallets_sort_target: str = "score"
        self._wc_debounce_sec: float = 0.25
        self._wc_wallets_search_last_apply_at: float = 0.0
        self._wc_positions_search_last_apply_at: float = 0.0
        self._wc_wallets_pending_search: str = ""
        self._wc_positions_pending_search: str = ""
        self._wc_wallets_error: str = ""
        self._wc_positions_error: str = ""
        self._wc_wallets_loading: bool = False
        self._wc_positions_loading: bool = False
        self._wc_last_wallets_meta: dict[str, Any] = {}
        self._wc_last_positions_meta: dict[str, Any] = {}

    def _ready_for_search_apply(self, table: str) -> bool:
        now = monotonic()
        if table == "wallets":
            if (now - self._wc_wallets_search_last_apply_at) < self._wc_debounce_sec:
                return False
            self._wc_wallets_search_last_apply_at = now
            return True
        if (now - self._wc_positions_search_last_apply_at) < self._wc_debounce_sec:
            return False
        self._wc_positions_search_last_apply_at = now
        return True
