from __future__ import annotations

import math
import threading
import uuid

from src.config import settings
from src.paper_trading.models import PaperSession, PaperSessionStatus, utc_now
from src.paper_trading.repository import PaperRepository


class PaperSessionManager:
    def __init__(self, repository: PaperRepository):
        self._repository = repository
        self._active_session: PaperSession | None = None
        self._lock = threading.RLock()

    def load_or_create(self) -> PaperSession:
        with self._lock:
            existing = self._repository.get_active_session()
            if existing:
                self._active_session = existing
                return existing
            return self.create_new_session(
                name="Paper Session",
                starting_bankroll=settings.paper_starting_bankroll,
            )

    def get_active_session(self) -> PaperSession:
        with self._lock:
            if self._active_session is None:
                return self.load_or_create()
            return self._active_session

    def create_new_session(self, name: str, starting_bankroll: float) -> PaperSession:
        with self._lock:
            now = utc_now()
            existing = self._repository.get_active_session()
            if existing:
                existing.status = PaperSessionStatus.ARCHIVED
                existing.last_updated_at = now
                self._repository.save_session(existing)

            session = PaperSession(
                session_id=str(uuid.uuid4()),
                name=name,
                starting_bankroll=starting_bankroll,
                current_bankroll=starting_bankroll,
                allocated_usdc=0.0,
                available_usdc=starting_bankroll,
                bankroll_history=[starting_bankroll],
                status=PaperSessionStatus.ACTIVE,
                started_at=now,
                last_updated_at=now,
                ttl=int(now.timestamp()) + settings.paper_data_ttl_days * 86400,
            )
            self._repository.save_session(session)
            self._active_session = session
            return session

    def deduct_stake(self, stake_usdc: float) -> None:
        with self._lock:
            session = self.get_active_session()
            if stake_usdc > session.available_usdc:
                raise ValueError("Insufficient paper bankroll.")
            session.allocated_usdc += stake_usdc
            session.available_usdc = session.current_bankroll - session.allocated_usdc
            session.last_updated_at = utc_now()
            self._repository.save_session(session)
            self._active_session = session

    def record_resolution(
        self,
        *,
        stake_usdc: float,
        pnl_realized: float,
        win: bool,
        session_id: str | None = None,
    ) -> PaperSession:
        with self._lock:
            session = self._repository.get_session(session_id) if session_id else self.get_active_session()
            if session is None:
                session = self.get_active_session()
            session.allocated_usdc = max(0.0, session.allocated_usdc - stake_usdc)
            session.current_bankroll += pnl_realized
            session.available_usdc = session.current_bankroll - session.allocated_usdc
            session.total_pnl += pnl_realized
            session.total_trades += 1
            if win:
                session.wins += 1
                session.gross_profit += pnl_realized
            else:
                session.losses += 1
                if pnl_realized < 0:
                    session.gross_loss += abs(pnl_realized)
            session.bankroll_history.append(session.current_bankroll)
            session.last_updated_at = utc_now()
            self.update_metrics(session)
            self._repository.save_session(session)
            if self._active_session and self._active_session.session_id == session.session_id:
                self._active_session = session
            return session

    def update_metrics(self, session: PaperSession | None = None) -> PaperSession:
        with self._lock:
            current = session or self.get_active_session()
            current.win_rate = current.wins / current.total_trades if current.total_trades else 0.0
            current.profit_factor = (
                current.gross_profit / current.gross_loss
                if current.gross_loss > 0
                else (current.gross_profit if current.gross_profit > 0 else 0.0)
            )

            current.sharpe_ratio = self._compute_sharpe(current.bankroll_history)
            current.max_drawdown = self._compute_max_drawdown(current.bankroll_history)
            return current

    @staticmethod
    def _compute_sharpe(bankroll_history: list[float]) -> float:
        if len(bankroll_history) < 2:
            return 0.0
        returns: list[float] = []
        for idx in range(len(bankroll_history) - 1):
            base = bankroll_history[idx]
            if base <= 0:
                continue
            returns.append(bankroll_history[idx + 1] / base - 1.0)
        if len(returns) < 2:
            return 0.0
        mean_ret = sum(returns) / len(returns)
        variance = sum((value - mean_ret) ** 2 for value in returns) / (len(returns) - 1)
        if variance <= 0:
            return 0.0
        return (mean_ret / math.sqrt(variance)) * math.sqrt(252.0)

    @staticmethod
    def _compute_max_drawdown(bankroll_history: list[float]) -> float:
        if not bankroll_history:
            return 0.0
        peak = bankroll_history[0]
        max_dd = 0.0
        for value in bankroll_history:
            if value > peak:
                peak = value
            if peak <= 0:
                continue
            drawdown = (peak - value) / peak
            if drawdown > max_dd:
                max_dd = drawdown
        return max_dd
