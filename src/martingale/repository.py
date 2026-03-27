from __future__ import annotations

from decimal import Decimal

from src.db.engine import get_table
from src.db.models import MartingaleEvent, MartingaleEventType, MartingaleSession, MartingaleSessionStatus


def _to_decimal(value: float) -> Decimal:
    return Decimal(str(value))


class MartingaleRepository:
    _PK = "MARTINGALE_SESSION#GLOBAL"

    def __init__(self, prefix: str | None = None) -> None:
        self._sessions_table = get_table("martingale_sessions", prefix=prefix)
        self._events_table = get_table("martingale_events", prefix=prefix)

    def save_session(self, session: MartingaleSession) -> None:
        import json

        sk = f"{session.started_at.isoformat()}#{session.session_id}"
        item: dict = {
            "pk": self._PK,
            "sk": sk,
            "session_id": session.session_id,
            "source": session.source,
            "strategy": session.strategy,
            "resolved_strategy": session.resolved_strategy,
            "status": session.status.value,
            "step": session.step,
            "base_stake": _to_decimal(session.base_stake),
            "current_stake": _to_decimal(session.current_stake),
            "accumulated_pnl": _to_decimal(session.accumulated_pnl),
            "max_steps": session.max_steps,
            "max_exposure_pct": _to_decimal(session.max_exposure_pct),
            "profile": session.profile,
            "strategy_state": json.dumps(session.strategy_state),
            "trigger_position_id": session.trigger_position_id,
            "started_at": session.started_at.isoformat(),
            "completed_at": session.completed_at.isoformat() if session.completed_at else None,
        }
        self._sessions_table.put_item(Item={k: v for k, v in item.items() if v is not None})

    def get_active_session(self) -> MartingaleSession | None:
        import json
        from datetime import datetime

        response = self._sessions_table.query(
            KeyConditionExpression="pk = :pk",
            ExpressionAttributeValues={":pk": self._PK},
            ScanIndexForward=False,
            Limit=20,
        )
        for item in response.get("Items", []):
            if item.get("status") == MartingaleSessionStatus.ACTIVE.value:
                return MartingaleSession(
                    session_id=item["session_id"],
                    source=item.get("source", "live"),
                    strategy=item["strategy"],
                    resolved_strategy=item.get("resolved_strategy"),
                    status=MartingaleSessionStatus(item["status"]),
                    step=int(item["step"]),
                    base_stake=float(item["base_stake"]),
                    current_stake=float(item["current_stake"]),
                    accumulated_pnl=float(item["accumulated_pnl"]),
                    max_steps=int(item["max_steps"]),
                    max_exposure_pct=float(item["max_exposure_pct"]),
                    profile=item["profile"],
                    strategy_state=json.loads(item.get("strategy_state", "{}")),
                    trigger_position_id=item["trigger_position_id"],
                    started_at=datetime.fromisoformat(item["started_at"]),
                    completed_at=datetime.fromisoformat(item["completed_at"]) if item.get("completed_at") else None,
                )
        return None

    def append_event(self, event: MartingaleEvent) -> None:
        sk = f"{event.created_at.isoformat()}#{event.event_id}"
        item: dict = {
            "pk": f"MARTINGALE_EVENT#{event.session_id}",
            "sk": sk,
            "event_id": event.event_id,
            "source": event.source,
            "session_id": event.session_id,
            "event_type": event.event_type.value,
            "position_id": event.position_id,
            "realized_pnl": _to_decimal(event.realized_pnl),
            "accumulated_pnl": _to_decimal(event.accumulated_pnl),
            "step_before": event.step_before,
            "step_after": event.step_after,
            "stake_before": _to_decimal(event.stake_before),
            "stake_after": _to_decimal(event.stake_after),
            "cap_hit": event.cap_hit,
            "cap_reason": event.cap_reason,
            "created_at": event.created_at.isoformat(),
        }
        self._events_table.put_item(Item={k: v for k, v in item.items() if v is not None})

    def get_events(self, session_id: str) -> list[MartingaleEvent]:
        from datetime import datetime

        response = self._events_table.query(
            KeyConditionExpression="pk = :pk",
            ExpressionAttributeValues={":pk": f"MARTINGALE_EVENT#{session_id}"},
            ScanIndexForward=True,
        )
        results: list[MartingaleEvent] = []
        for item in response.get("Items", []):
            results.append(
                MartingaleEvent(
                    event_id=item["event_id"],
                    source=item.get("source", "live"),
                    session_id=item["session_id"],
                    event_type=MartingaleEventType(item["event_type"]),
                    position_id=item["position_id"],
                    realized_pnl=float(item["realized_pnl"]),
                    accumulated_pnl=float(item["accumulated_pnl"]),
                    step_before=int(item["step_before"]),
                    step_after=int(item["step_after"]),
                    stake_before=float(item["stake_before"]),
                    stake_after=float(item["stake_after"]),
                    cap_hit=bool(item.get("cap_hit", False)),
                    cap_reason=item.get("cap_reason"),
                    created_at=datetime.fromisoformat(item["created_at"]),
                )
            )
        return results
