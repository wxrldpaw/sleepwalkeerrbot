from aiogram.fsm.context import FSMContext
from sqlalchemy import delete

from database.core import async_session_maker
from database.models import Post


async def discard_draft(state: FSMContext) -> None:
    post_id = (await state.get_data()).get("current_post_id")
    if not post_id:
        return
    async with async_session_maker() as session:
        await session.execute(delete(Post).where(Post.id == post_id, Post.status == "draft"))
        await session.commit()
