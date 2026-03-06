from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    BOT_TOKEN: str
    ADMIN_ID: int
    GROUP_ID: int  # ID группы для итогов
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/quiz.db"
    
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

config = Settings()
