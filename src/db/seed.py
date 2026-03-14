from sqlalchemy.orm import Session

from src.db.models import RiskProfileConfig


PROFILES = [
    {
        "name": "light",
        "max_loss_day_pct": 2.0,
        "max_stake_trade_pct": 1.0,
        "max_open_positions": 3,
        "kelly_fraction": 0.25,
        "kelly_cap_pct": 2.0,
    },
    {
        "name": "balanced",
        "max_loss_day_pct": 5.0,
        "max_stake_trade_pct": 3.0,
        "max_open_positions": 7,
        "kelly_fraction": 0.5,
        "kelly_cap_pct": 5.0,
    },
    {
        "name": "aggressive",
        "max_loss_day_pct": 10.0,
        "max_stake_trade_pct": 7.0,
        "max_open_positions": 15,
        "kelly_fraction": 0.75,
        "kelly_cap_pct": 10.0,
    },
]


def seed_risk_profiles(session: Session) -> None:
    for profile in PROFILES:
        exists = session.query(RiskProfileConfig).filter_by(name=profile["name"]).first()
        if not exists:
            session.add(RiskProfileConfig(**profile))
    session.commit()
