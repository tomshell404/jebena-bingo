from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from config import settings


class Base(DeclarativeBase):
    pass


is_sqlite = settings.DATABASE_URL.startswith("sqlite")

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    future=True,
    connect_args={"check_same_thread": False} if is_sqlite else {},
)

if is_sqlite:
    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.execute("PRAGMA encoding='UTF-8';")
        cursor.close()


async_session_factory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


@asynccontextmanager
async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session


DEFAULT_SETTINGS = {
    "house_commission_pct": str(settings.DEFAULT_HOUSE_COMMISSION_PCT),
    "telebirr_number": "+251911000000",
    "telebirr_name": "Jebena Bingo Agent",
    "cbe_birr_number": "+251911000001",
    "cbe_birr_name": "Jebena Bingo CBE Birr",
    "cbe_account": "1000123456789",
    "cbe_name": "Jebena Bingo PLC",
    "min_deposit": str(settings.MIN_DEPOSIT_ETB),
    "min_withdraw": str(settings.MIN_WITHDRAW_ETB),
    "welcome_bonus": str(settings.WELCOME_BONUS_ETB),
    "referral_bonus": str(settings.REFERRAL_BONUS_ETB),
}


async def init_db() -> None:
    import models  # noqa: F401 - register models on Base.metadata

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if is_sqlite:
            cols = (await conn.exec_driver_sql("PRAGMA table_info(users)")).fetchall()
            col_names = {c[1] for c in cols}
            if "password_hash" not in col_names:
                await conn.exec_driver_sql("ALTER TABLE users ADD COLUMN password_hash VARCHAR(256)")

    async with async_session_factory() as session:
        for key, value in DEFAULT_SETTINGS.items():
            existing = await session.scalar(
                select(models.SystemSetting).where(models.SystemSetting.key == key)
            )
            if existing is None:
                session.add(models.SystemSetting(key=key, value=value))
        await session.commit()
