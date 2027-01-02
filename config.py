import os
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"


def resolve_data_dir() -> Path:
    raw = os.environ.get("DATA_DIR", "").strip()
    target = Path(raw) if raw else (BASE_DIR / "data")
    target.mkdir(parents=True, exist_ok=True)
    return target


DATA_DIR = resolve_data_dir()
DEFAULT_DB_PATH = DATA_DIR / "bingo_habesha.db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    BOT_TOKEN: str = "YOUR_TELEGRAM_BOT_TOKEN_HERE"
    BOT_USERNAME: str = "jebena_bingo_bot"
    ADMIN_IDS: str = ""
    WEBAPP_URL: str = os.environ.get("RENDER_EXTERNAL_URL", "http://127.0.0.1:8000")
    TEST_MODE: bool = True

    DATABASE_URL: str = f"sqlite+aiosqlite:///{DEFAULT_DB_PATH.as_posix()}"

    ADMIN_PASSWORD: str = "habesha_admin_2025"
    SESSION_SECRET: str = "bingo_habesha_dev_secret_key_change_in_prod"

    HOST: str = "0.0.0.0" if os.environ.get("RENDER") else "127.0.0.1"
    PORT: int = int(os.environ.get("PORT", "8000"))

    DEFAULT_HOUSE_COMMISSION_PCT: float = 15.0
    LOBBY_COUNTDOWN_SECONDS: int = 30
    BALL_DRAW_INTERVAL_SECONDS: float = 3.5
    WELCOME_BONUS_ETB: float = 25.0
    REFERRAL_BONUS_ETB: float = 25.0
    MIN_DEPOSIT_ETB: float = 20.0
    MIN_WITHDRAW_ETB: float = 50.0

    STAKES: List[int] = [10]

    @property
    def admin_id_list(self) -> List[int]:
        ids: List[int] = []
        for part in self.ADMIN_IDS.split(","):
            part = part.strip()
            if part.isdigit():
                ids.append(int(part))
        return ids

    @property
    def has_valid_bot_token(self) -> bool:
        return bool(
            self.BOT_TOKEN
            and self.BOT_TOKEN != "YOUR_TELEGRAM_BOT_TOKEN_HERE"
            and ":" in self.BOT_TOKEN
        )


settings = Settings()
