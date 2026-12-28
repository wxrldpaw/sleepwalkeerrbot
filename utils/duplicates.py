import asyncio
import io
import logging
from collections.abc import Awaitable, Callable

from aiogram import Bot
from PIL import Image
from sqlalchemy import delete, select

from database.core import async_session_maker
from database.models import MediaFingerprint, Post

logger = logging.getLogger(__name__)

MAX_DISTANCE = 5
MAX_THUMB_BYTES = 1024 * 1024
IGNORED_STATUSES = ("draft", "withdrawn")


def image_hash(data: bytes) -> str | None:
    with Image.open(io.BytesIO(data)) as image:
        pixels = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS).tobytes()

    bits = 0
    for row in range(8):
        for column in range(8):
            offset = row * 9 + column
            bits = bits << 1 | (pixels[offset] > pixels[offset + 1])

    if bits.bit_count() < 4 or bits.bit_count() > 60:
        return None
    return f"{bits:016x}"


async def save_fingerprints(bot: Bot, post: Post, on_file: Callable[[int], Awaitable[None]]) -> None:
    rows = []
    for index, item in enumerate(post.media_content):
        await on_file(index)
        if not item.get("file_unique_id"):
            continue
        phash = None
        if item.get("thumb_id"):
            try:
                file = await bot.get_file(item["thumb_id"], request_timeout=10)
                if (file.file_size or 0) <= MAX_THUMB_BYTES:
                    buffer = await bot.download_file(file.file_path, timeout=10)
                    phash = await asyncio.to_thread(image_hash, buffer.read())
            except Exception as e:
                logger.warning("Не удалось посчитать хеш файла поста #%s: %s", post.id, type(e).__name__)
        rows.append(MediaFingerprint(post_id=post.id, file_unique_id=item["file_unique_id"], phash=phash))

    async with async_session_maker() as session:
        await session.execute(delete(MediaFingerprint).where(MediaFingerprint.post_id == post.id))
        session.add_all(rows)
        await session.commit()


async def find_duplicates(post_id: int) -> tuple[list[int], list[int]]:
    async with async_session_maker() as session:
        own = list(await session.scalars(select(MediaFingerprint).where(MediaFingerprint.post_id == post_id)))
        if not own:
            return [], []
        others = (await session.execute(
            select(MediaFingerprint.post_id, MediaFingerprint.file_unique_id, MediaFingerprint.phash)
            .join(Post, Post.id == MediaFingerprint.post_id)
            .where(MediaFingerprint.post_id < post_id, Post.status.not_in(IGNORED_STATUSES))
        )).all()

    own_ids = {row.file_unique_id for row in own}
    own_hashes = [int(row.phash, 16) for row in own if row.phash]
    same, similar = set(), set()
    for other_id, file_unique_id, phash in others:
        if file_unique_id in own_ids:
            same.add(other_id)
        elif phash and any((int(phash, 16) ^ value).bit_count() <= MAX_DISTANCE for value in own_hashes):
            similar.add(other_id)
    return sorted(same), sorted(similar - same)
