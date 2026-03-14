from enum import Enum

from pydantic_settings import BaseSettings, SettingsConfigDict


class RiskProfile(str, Enum):
    LIGHT = "light"
    BALANCED = "balanced"
    AGGRESSIVE = "aggressive"


class SizingMode(str, Enum):
    PERCENT = "percent"
    KELLY = "kelly"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Polymarket
    polymarket_host: str = "https://clob.polymarket.com"
    polymarket_chain_id: int = 137
    polymarket_private_key: str
    polymarket_funder_address: str
    polymarket_signature_type: int = 2
    polymarket_api_key: str
    polymarket_api_secret: str
    polymarket_api_passphrase: str

    # Grok
    grok_api_key: str
    grok_base_url: str = "https://api.x.ai"
    grok_timeout_seconds: float = 15.0

    # AWS
    aws_region: str = "ap-southeast-1"
    aws_secrets_manager_prefix: str = "polymarket-bot"

    # Runtime
    env: str = "dev"
    log_level: str = "info"
    dry_run: bool = True
    risk_profile: RiskProfile = RiskProfile.AGGRESSIVE
    sizing_mode: SizingMode = SizingMode.PERCENT
    confidence_threshold: float = 0.60

    # DB
    database_url: str = "postgresql+psycopg2://bot:bot@localhost:5432/botdb"

    # SQS
    sqs_market_candidates_url: str = ""
    sqs_enriched_signals_url: str = ""
    sqs_trade_decisions_url: str = ""
    sqs_execution_results_url: str = ""


settings = Settings()
