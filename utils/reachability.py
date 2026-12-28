from sqlalchemy import update

from database.core import async_session_maker
from database.models import User


async def set_bot_blocked(user_id: int, blocked: bool) -> None:
    async with async_session_maker() as session:
        await session.execute(
            update(User)
            .where(User.user_id == user_id, User.is_bot_blocked != blocked)
            .values(is_bot_blocked=blocked)
        )
        await session.commit()
