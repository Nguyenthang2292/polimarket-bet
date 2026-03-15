from __future__ import annotations

from typing import Any


class PaperTradingSession:
    def __init__(self, starting_bankroll: float):
        self.starting_bankroll = starting_bankroll
        self.current_bankroll = starting_bankroll
        self.open_positions: list[dict[str, Any]] = []
        self.closed_positions: list[dict[str, Any]] = []

    def record_enter(self, market_id: str, stake: float, entry_price: float, side: str) -> None:
        self.open_positions.append(
            {
                "market_id": market_id,
                "stake": stake,
                "entry_price": entry_price,
                "side": side,
            }
        )
        self.current_bankroll -= stake

    def record_exit(self, market_id: str, exit_price: float, reason: str) -> None:
        position = next((p for p in self.open_positions if p["market_id"] == market_id), None)
        if not position:
            raise ValueError(f"No open position for {market_id}")

        self.open_positions.remove(position)

        shares = position["stake"] / position["entry_price"]
        proceeds = shares * exit_price
        pnl = proceeds - position["stake"]

        self.current_bankroll += proceeds
        self.closed_positions.append(
            {
                **position,
                "exit_price": exit_price,
                "pnl": pnl,
                "reason": reason,
            }
        )

    def summary(self) -> dict[str, Any]:
        total = len(self.closed_positions)
        wins = sum(1 for p in self.closed_positions if p["pnl"] > 0)
        total_pnl = sum(p["pnl"] for p in self.closed_positions)
        return {
            "total_trades": total,
            "win_rate": wins / total if total > 0 else 0.0,
            "total_pnl": total_pnl,
            "current_bankroll": self.current_bankroll,
            "open_positions": len(self.open_positions),
        }
