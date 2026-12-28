from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, SecretStr

version = "3.0.0"

class Settings(BaseSettings):

    BOT_TOKEN: SecretStr
    BOT_USERNAME: str

    CHANNEL_ID: int
    CHANNEL_USERNAME: str

    DISCUSSION_CHAT_ID: int
    MODERATION_CHAT_ID: int

    ADMIN_ID: int
    DB_URL: str

    TIMEZONE: str = "Europe/Kyiv"
    POST_INTERVAL_MINUTES: int = Field(default=60, ge=0)
    BACKUP_HOUR: int = Field(default=5, ge=0, le=23)

    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8')

config = Settings()
