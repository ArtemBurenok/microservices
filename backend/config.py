import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    # Database
    DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://user:password@localhost:5432/auth_db")

    # JWT
    SECRET_KEY = os.getenv("SECRET_KEY", "your-secret-key-here-change-in-production")
    ALGORITHM = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES = 30
    REFRESH_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 дней

    # Redis
    REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
    REDIS_SESSION_PREFIX = "session:"
    SESSION_EXPIRE_MINUTES = 60 * 24  # 24 часа

    # CORS
    ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]


settings = Settings()
