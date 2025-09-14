import redis
from config import settings
from typing import Optional


class RedisClient:
    def __init__(self):
        self.redis_client = redis.Redis.from_url(
            settings.REDIS_URL,
            decode_responses=False,
            socket_timeout=5,
            socket_connect_timeout=5,
            retry_on_timeout=True
        )

    async def set_session(self, session_id: str, user_id: int, expire_minutes: int = None):
        """Сохранить сессию в Redis"""
        if expire_minutes is None:
            expire_minutes = settings.SESSION_EXPIRE_MINUTES

        key = f"{settings.REDIS_SESSION_PREFIX}{session_id}"

        self.redis_client.setex(key, expire_minutes * 60, str(user_id))

    async def get_session(self, session_id: str) -> Optional[int]:
        """Получить user_id из сессии"""
        key = f"{settings.REDIS_SESSION_PREFIX}{session_id}"
        user_id_str = self.redis_client.get(key)
        if user_id_str:
            return int(user_id_str.decode('utf-8'))
        return None

    async def delete_session(self, session_id: str):
        """Удалить сессию из Redis"""
        key = f"{settings.REDIS_SESSION_PREFIX}{session_id}"
        self.redis_client.delete(key)

    async def health_check(self) -> bool:
        """Проверка соединения с Redis"""
        try:
            return self.redis_client.ping()
        except redis.RedisError:
            return False


redis_client = RedisClient()
