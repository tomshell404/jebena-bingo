from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from config import BASE_DIR, DATA_DIR, settings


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
    "telebirr_number": "0963236404",
    "telebirr_name": "Feraol",
    "cbe_birr_number": "0912616604",
    "cbe_birr_name": "Firaol",
    "cbe_account": "1000123456789",
    "cbe_name": "Jebena Bingo PLC",
    "telebirr_receipt_base_url": "https://transactioninfo.ethiotelecom.et",
    "cbebirr_receipt_base_url": "https://cbepay1.cbe.com.et",
    "receipt_relay_url": "",
    "receipt_relay_secret": "",
    "min_deposit": str(settings.MIN_DEPOSIT_ETB),
    "min_withdraw": str(settings.MIN_WITHDRAW_ETB),
    "welcome_bonus": "25",
    "welcome_bonus_enabled": "true",
    "deposit_bonus_enabled": "true",
    "deposit_bonus_pct": "50",
    "deposit_bonus_max_etb": "500",
    "deposit_bonus_min_deposit_etb": "20",
    "bonus_wagering_multiplier": "1",
    "referral_bonus": str(settings.REFERRAL_BONUS_ETB),
    "withdraw_registered_phone_only": "true",
}


async def init_db() -> None:
    import shutil
    import models  # noqa: F401 - register models on Base.metadata

    # One-time safe migration: if an old DB exists in project root and DATA_DIR has none, copy it without overwriting
    if is_sqlite:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        legacy_db = BASE_DIR / "bingo_habesha.db"
        target_db = DATA_DIR / "bingo_habesha.db"
        if legacy_db.exists() and not target_db.exists():
            shutil.copy2(legacy_db, target_db)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if is_sqlite:
            cols = (await conn.exec_driver_sql("PRAGMA table_info(users)")).fetchall()
            col_names = {c[1] for c in cols}
            if "password_hash" not in col_names:
                await conn.exec_driver_sql("ALTER TABLE users ADD COLUMN password_hash VARCHAR(256)")
            if "withdrawable_balance" not in col_names:
                await conn.exec_driver_sql("ALTER TABLE users ADD COLUMN withdrawable_balance FLOAT NOT NULL DEFAULT 0.0")
            if "bonus_wager_required" not in col_names:
                await conn.exec_driver_sql("ALTER TABLE users ADD COLUMN bonus_wager_required FLOAT NOT NULL DEFAULT 0.0")
            if "bonus_wagered" not in col_names:
                await conn.exec_driver_sql("ALTER TABLE users ADD COLUMN bonus_wagered FLOAT NOT NULL DEFAULT 0.0")
            if "broadcast_opt_out" not in col_names:
                await conn.exec_driver_sql("ALTER TABLE users ADD COLUMN broadcast_opt_out BOOLEAN NOT NULL DEFAULT 0")
            if "is_deleted" not in col_names:
                await conn.exec_driver_sql("ALTER TABLE users ADD COLUMN is_deleted BOOLEAN NOT NULL DEFAULT 0")
            if "deleted_at" not in col_names:
                await conn.exec_driver_sql("ALTER TABLE users ADD COLUMN deleted_at DATETIME")

            p_cols = {c[1] for c in (await conn.exec_driver_sql("PRAGMA table_info(promo_codes)")).fetchall()}
            if "expires_at" not in p_cols:
                await conn.exec_driver_sql("ALTER TABLE promo_codes ADD COLUMN expires_at DATETIME")

            pr_cols = {c[1] for c in (await conn.exec_driver_sql("PRAGMA table_info(promo_redemptions)")).fetchall()}
            if "phone_number" not in pr_cols:
                await conn.exec_driver_sql("ALTER TABLE promo_redemptions ADD COLUMN phone_number VARCHAR(32)")
        else:
            await conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS withdrawable_balance DOUBLE PRECISION NOT NULL DEFAULT 0.0"
            )
            await conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS bonus_wager_required DOUBLE PRECISION NOT NULL DEFAULT 0.0"
            )
            await conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS bonus_wagered DOUBLE PRECISION NOT NULL DEFAULT 0.0"
            )
            await conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS broadcast_opt_out BOOLEAN NOT NULL DEFAULT FALSE"
            )
            await conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN NOT NULL DEFAULT FALSE"
            )
            await conn.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ"
            )
            await conn.exec_driver_sql(
                "ALTER TABLE promo_codes ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ"
            )
            await conn.exec_driver_sql(
                "ALTER TABLE promo_redemptions ADD COLUMN IF NOT EXISTS phone_number VARCHAR(32)"
            )

    async with async_session_factory() as session:
        for key, value in DEFAULT_SETTINGS.items():
            existing = await session.scalar(
                select(models.SystemSetting).where(models.SystemSetting.key == key)
            )
            if existing is None:
                session.add(models.SystemSetting(key=key, value=value))
            elif (
                (key == "telebirr_number" and existing.value == "+251911000000")
                or (key == "telebirr_name" and existing.value in ("Jebena Bingo Agent", "Bingo Habesha Agent"))
                or (key == "cbe_birr_number" and existing.value == "+251911000001")
                or (key == "cbe_birr_name" and existing.value in ("Jebena Bingo CBE Birr", "Bingo Habesha CBE Birr"))
            ):
                existing.value = value
        await session.commit()
