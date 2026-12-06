from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    BLINK_TENANT: str
    BLINK_API_KEY: SecretStr
    BLINK_WS_ID: str
    api_timeout: int = 30
    log_level: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
