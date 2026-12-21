"""Lock out a username+IP after too many failed logins.

Every attempt reserves a slot atomically (INCR) *before* the password is checked, so parallel
requests cannot get more than ``max_failures`` guesses in. A successful login clears the counter.
"""

from redis.asyncio import Redis

_KEY = "rpbx:login_fail:{}:{}"


def _key(username: str, ip: str) -> str:
    return _KEY.format(username.lower(), ip)


async def reserve_attempt(
    redis: Redis, username: str, ip: str, max_failures: int, lock_seconds: int
) -> int:
    """Count this attempt. Returns 0 if it may proceed, else seconds until the lock ends."""
    key = _key(username, ip)
    pipe = redis.pipeline(transaction=True)
    pipe.incr(key)
    pipe.expire(key, lock_seconds, nx=True)  # window starts at the first failed attempt
    pipe.ttl(key)
    count, _, ttl = await pipe.execute()
    if int(count) > max_failures:
        return max(int(ttl), 1)
    return 0


async def reset(redis: Redis, username: str, ip: str) -> None:
    await redis.delete(_key(username, ip))
