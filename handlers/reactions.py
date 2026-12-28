from aiogram import F, Router
from aiogram.types import MessageReactionCountUpdated
from sqlalchemy import update

from config import config
from database.core import async_session_maker
from database.models import Post

router = Router()


@router.message_reaction_count(F.chat.id == config.CHANNEL_ID)
async def on_reactions(event: MessageReactionCountUpdated):
    total = sum(reaction.total_count for reaction in event.reactions)
    async with async_session_maker() as session:
        await session.execute(
            update(Post).where(Post.channel_message_id == event.message_id).values(reactions=total)
        )
        await session.commit()
