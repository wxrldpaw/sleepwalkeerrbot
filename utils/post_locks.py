import time
from dataclasses import dataclass

from aiogram.types import User

LOCK_SECONDS = 300


@dataclass
class PostLock:
    user_id: int
    name: str
    expires: float


_locks: dict[int, PostLock] = {}


def holder(post_id: int) -> PostLock | None:
    lock = _locks.get(post_id)
    if lock and lock.expires <= time.monotonic():
        del _locks[post_id]
        return None
    return lock


def acquire(post_id: int, user: User) -> bool:
    lock = holder(post_id)
    if lock and lock.user_id != user.id:
        return False
    for other_id in [key for key, value in _locks.items() if value.user_id == user.id]:
        del _locks[other_id]
    _locks[post_id] = PostLock(user.id, user.full_name, time.monotonic() + LOCK_SECONDS)
    return True


def release(post_id: int, user_id: int) -> None:
    lock = _locks.get(post_id)
    if lock and lock.user_id == user_id:
        del _locks[post_id]


def busy_text(post_id: int) -> str:
    lock = holder(post_id)
    name = lock.name[:60] if lock else "другой модератор"
    return f"🔒 Пост #post_{post_id} сейчас разбирает {name}. Если он не закончит, пост освободится за 5 минут."
