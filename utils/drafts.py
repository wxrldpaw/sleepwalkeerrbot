import logging
from datetime import datetime, timedelta

from aiogram.fsm.context import FSMContext
from sqlalchemy import delete, select

from database.core import async_session_maker
from database.models import MediaFingerprint, Post

logger = logging.getLogger(__name__)

DRAFT_LIFETIME = timedelta(days=7)


async def discard_draft(state: FSMContext) -> bool:
    post_id = (await state.get_data()).get("current_post_id")
    if not post_id:
        return False
    async with async_session_maker() as session:
        result = await session.execute(
            delete(Post).where(Post.id == post_id, Post.user_id == state.key.user_id, Post.status == "draft")
        )
        if result.rowcount:
            await session.execute(delete(MediaFingerprint).where(MediaFingerprint.post_id == post_id))
        await session.commit()
        return bool(result.rowcount)


async def delete_abandoned_drafts() -> None:
    async with async_session_maker() as session:
        result = await session.execute(
            delete(Post).where(Post.status == "draft", Post.created_at < datetime.utcnow() - DRAFT_LIFETIME)
        )
        await session.execute(delete(MediaFingerprint).where(MediaFingerprint.post_id.not_in(select(Post.id))))
        await session.commit()
    if result.rowcount:
        logger.info("Удалено брошенных черновиков: %s", result.rowcount)
