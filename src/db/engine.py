from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.config import settings


def get_engine():
    return create_engine(settings.database_url, pool_pre_ping=True)


def get_session_factory():
    engine = get_engine()
    return sessionmaker(bind=engine, expire_on_commit=False)
