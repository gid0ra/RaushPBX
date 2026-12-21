"""Lock out a username+IP after too many failed logins."""

from redis.asyncio import Redis

_KEY = "rpbx:login_fail:{}:{}"


def _key(username: str, ip: str) -> str:
    return _KEY.format(username.lower(), ip)


async def locked_for(redis: Redis, username: str, ip: str, max_failures: int) -> int:
    """Seconds until the lock ends, or 0 if not locked."""
    key = _key(username, ip)
    count = await redis.get(key)
    if count is not None and int(count) >= max_failures:
        return max(await redis.ttl(key), 1)
    return 0


async def record_failure(redis: Redis, username: str, ip: str, lock_seconds: int) -> int:
    key = _key(username, ip)
    pipe = redis.pipeline()
    pipe.incr(key)
    pipe.expire(key, lock_seconds)
    count, _ = await pipe.execute()
    return int(count)


async def reset(redis: Redis, username: str, ip: str) -> None:
    await redis.delete(_key(username, ip))
