import logging
from datetime import datetime
from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware, html
from aiogram.enums import ChatType
from aiogram.types import Message, CallbackQuery
from sqlalchemy.exc import IntegrityError

from config import config
from database.core import async_session_maker
from database.models import User

logger = logging.getLogger(__name__)

TELEGRAM_SERVICE_ID = 777000


class UserControlMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[Message, Dict[str, Any]], Awaitable[Any]],
        event: Message | CallbackQuery,
        data: Dict[str, Any]
    ) -> Any:
        tg_user = event.from_user
        if not tg_user or tg_user.is_bot or tg_user.id == TELEGRAM_SERVICE_ID:
            return await handler(event, data)

        message = event if isinstance(event, Message) else event.message
        chat = message.chat if message else None
        is_private = chat is None or chat.type == ChatType.PRIVATE
        is_bot_chat = is_private or chat.id == config.MODERATION_CHAT_ID

        async with async_session_maker() as session:
            user = await session.get(User, tg_user.id)

            if user is None:
                if is_bot_chat:
                    await self._register(session, tg_user)
                    data["is_new_user"] = True
                return await handler(event, data)

            if is_private and user.is_bot_blocked:
                user.is_bot_blocked = False
                await session.commit()

            if user.banned_reason is not None and user.user_id != config.ADMIN_ID:
                if user.banned_until is None or user.banned_until > datetime.utcnow():
                    if is_bot_chat or isinstance(event, CallbackQuery):
                        await self._notify_banned(event, user)
                    return

                user.banned_until = None
                user.banned_reason = None
                logger.info("Срок бана истёк, пользователь %s разбанен", user.user_id)

            user.username = tg_user.username
            if user.user_id == config.ADMIN_ID:
                user.is_admin = True
            await session.commit()

        return await handler(event, data)

    @staticmethod
    async def _register(session, tg_user) -> None:
        session.add(User(
            user_id=tg_user.id,
            username=tg_user.username,
            full_name=tg_user.full_name,
            is_admin=tg_user.id == config.ADMIN_ID
        ))
        try:
            await session.commit()
            logger.info("Новый пользователь: %s", tg_user.id)
        except IntegrityError:
            await session.rollback()

    @staticmethod
    async def _notify_banned(event: Message | CallbackQuery, user: User) -> None:
        if isinstance(event, CallbackQuery):
            term = "навсегда" if user.banned_until is None else "временно"
            await event.answer(f"⛔️ Вы заблокированы {term}.", show_alert=True)
            return

        term = "НАВСЕГДА" if user.banned_until is None else f"до {user.banned_until.strftime('%d.%m.%Y %H:%M')} UTC"
        await event.answer(
            f"<b>⛔️ Вы заблокированы в боте {term}.</b>\n📝 Причина: {html.quote(user.banned_reason)}"
        )
