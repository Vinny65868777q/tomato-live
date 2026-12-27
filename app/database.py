import os

from sqlalchemy.ext.asyncio import create_async_engine
from redis.asyncio import Redis

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ["REDIS_URL"]


engine = create_async_engine(
    DATABASE_URL,
    pool_pre_ping=True
)

redis_client = Redis.from_url(
    REDIS_URL,
    decode_responses=True,
    socket_connect_timeout=3,
    socket_timeout=3
)


SessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False
)


async def get_db():
    async with SessionLocal() as session:
        yield session