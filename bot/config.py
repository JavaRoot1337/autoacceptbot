from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    bot_token: SecretStr
    owner_id: int
    db_path: Path = BASE_DIR / "data" / "bot.db"
    backup_dir: Path = BASE_DIR / "data" / "backups"
    log_level: str = "INFO"
    queue_rate_per_sec: int = 22
