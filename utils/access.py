from config import config
from database.core import async_session_maker
from database.models import User


async def is_admin(user_id: int) -> bool:
    if user_id == config.ADMIN_ID:
        return True
    async with async_session_maker() as session:
        user = await session.get(User, user_id)
        return bool(user and user.is_admin)
