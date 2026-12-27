from fastapi import HTTPException
from redis.exceptions import RedisError

from app.database import redis_client


# Atomically increase the counter and set its expiry
RATE_LIMIT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])

if count == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end

local ttl = redis.call('TTL', KEYS[1])

return {count, ttl}
"""


async def enforce_rate_limit(
    scope,
    user_id,
    limit,
    window_seconds=60
):

    # Each user and API has its own counter
    key = f"rate_limit:{scope}:{user_id}"

    try:
        count, ttl = await redis_client.eval(
            RATE_LIMIT_SCRIPT,
            1,
            key,
            window_seconds
        )

    except RedisError:
        raise HTTPException(
            503,
            "Rate limiting service unavailable"
        )

    # Reject excessive requests
    if count > limit:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please try again later.",
            headers={
                "Retry-After": str(max(1, ttl))
            }
        )