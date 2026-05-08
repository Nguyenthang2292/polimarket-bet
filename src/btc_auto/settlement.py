from __future__ import annotations

from typing import Protocol


class SettlementService(Protocol):
    async def get_token_balances(self, token_ids: list[str]) -> dict[str, float]: ...

    async def merge_positions(self, condition_id: str, amount_shares: float) -> str: ...

    async def redeem_positions(self, condition_id: str) -> str: ...


class NullSettlementService:
    async def get_token_balances(self, token_ids: list[str]) -> dict[str, float]:
        return {token_id: 0.0 for token_id in token_ids}

    async def merge_positions(self, condition_id: str, amount_shares: float) -> str:
        _ = (condition_id, amount_shares)
        return ""

    async def redeem_positions(self, condition_id: str) -> str:
        _ = condition_id
        return ""
