"""Server-side panel sessions stored in Redis.

The browser only holds an opaque random token (httpOnly cookie). Redis keeps the session under the
token's SHA-256, so a Redis dump does not contain usable tokens. Sessions expire after an idle
period and after an absolute lifetime, and can be revoked immediately (logout, user disabled).
"""

import hashlib
import secrets
import time
from dataclasses import dataclass

from redis.asyncio import Redis

COOKIE_NAME = "rpbx_session"
_SESSION = "rpbx:sess:{}"
_USER_SESSIONS = "rpbx:user_sess:{}"
_CONFIRM = """
if redis.call('exists', KEYS[1]) == 1 then
  redis.call('hset', KEYS[1], 'confirmed', ARGV[1])
end
"""


@dataclass(frozen=True)
class Session:
    key: str
    user_id: int
    created_at: float
    confirmed_at: float  # when the user last gave the password


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_session(redis: Redis, user_id: int, idle_seconds: int) -> str:
    token = secrets.token_urlsafe(32)
    key = _digest(token)
    pipe = redis.pipeline()
    pipe.hset(_SESSION.format(key), mapping={"uid": user_id, "created": time.time()})
    pipe.expire(_SESSION.format(key), idle_seconds)
    pipe.sadd(_USER_SESSIONS.format(user_id), key)
    await pipe.execute()
    return token


async def load_session(
    redis: Redis, token: str, idle_seconds: int, absolute_seconds: int
) -> Session | None:
    key = _digest(token)
    data = await redis.hgetall(_SESSION.format(key))
    if not data:
        return None
    created = float(data["created"])
    session = Session(
        key=key,
        user_id=int(data["uid"]),
        created_at=created,
        confirmed_at=float(data.get("confirmed", created)),
    )
    if time.time() - session.created_at > absolute_seconds:
        await delete_session(redis, session)
        return None
    await redis.expire(_SESSION.format(key), idle_seconds)  # sliding idle timeout
    return session


async def confirm_session(redis: Redis, session: Session) -> None:
    """The password was given again. A session that has ended meanwhile does not come back."""
    await redis.eval(_CONFIRM, 1, _SESSION.format(session.key), str(time.time()))


async def delete_session(redis: Redis, session: Session) -> None:
    pipe = redis.pipeline()
    pipe.delete(_SESSION.format(session.key))
    pipe.srem(_USER_SESSIONS.format(session.user_id), session.key)
    await pipe.execute()


async def delete_token(redis: Redis, token: str, user_id: int) -> None:
    await delete_session(
        redis, Session(key=_digest(token), user_id=user_id, created_at=0, confirmed_at=0)
    )


async def delete_user_sessions(redis: Redis, user_id: int) -> int:
    keys = await redis.smembers(_USER_SESSIONS.format(user_id))
    pipe = redis.pipeline()
    for key in keys:
        pipe.delete(_SESSION.format(key))
    pipe.delete(_USER_SESSIONS.format(user_id))
    await pipe.execute()
    return len(keys)
