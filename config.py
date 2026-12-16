"""Konfiguratsiya sozlamalari."""

from dataclasses import dataclass
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Config:
    bot_token: str
    timezone: ZoneInfo
    repeat_interval_seconds: int
    db_path: Path
    database_url: str
    port: int | None
    allowed_user_ids: frozenset[int]


def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token == "YOUR_TELEGRAM_BOT_TOKEN":
        raise ValueError(
            "BOT_TOKEN topilmadi! .env faylini yarating va @BotFather bergan tokenni kiriting."
        )

    tz_name = os.getenv("TIMEZONE", "Asia/Tashkent").strip() or "Asia/Tashkent"
    timezone = ZoneInfo(tz_name)

    raw_interval = os.getenv("REPEAT_INTERVAL_SECONDS", "60").strip()
    try:
        repeat_interval = max(10, int(raw_interval))
    except ValueError as exc:
        raise ValueError("REPEAT_INTERVAL_SECONDS butun son bo'lishi kerak.") from exc

    raw_allowed = os.getenv("ALLOWED_USER_IDS", "").strip()
    allowed_ids: set[int] = set()
    if raw_allowed:
        for item in raw_allowed.split(","):
            item = item.strip()
            if item:
                allowed_ids.add(int(item))

    database_url = os.getenv("DATABASE_URL", "").strip()

    raw_port = os.getenv("PORT", "").strip()
    port = int(raw_port) if raw_port else None

    return Config(
        bot_token=token,
        timezone=timezone,
        repeat_interval_seconds=repeat_interval,
        db_path=BASE_DIR / "reminders.db",
        database_url=database_url,
        port=port,
        allowed_user_ids=frozenset(allowed_ids),
    )
