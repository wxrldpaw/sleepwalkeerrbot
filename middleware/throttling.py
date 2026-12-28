from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Message

from config import config
from utils.limits import RateLimiter


class ThrottlingMiddleware(BaseMiddleware):
    def __init__(self, limit: int = 20, period: float = 10):
        self.events = RateLimiter(limit, period)
        self.warnings = RateLimiter(1, period)
        self.last_album: dict[int, str] = {}

    async def __call__(self, handler, event: Message | CallbackQuery, data):
        message = event if isinstance(event, Message) else event.message
        user = event.from_user
        if not user or user.id == config.ADMIN_ID or (message and message.chat.type != ChatType.PRIVATE):
            return await handler(event, data)

        album = event.media_group_id if isinstance(event, Message) else None
        if album:
            if self.last_album.get(user.id) == album:
                return await handler(event, data)
            if len(self.last_album) > 10_000:
                self.last_album.clear()

        if self.events.allow(user.id):
            if album:
                self.last_album[user.id] = album
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            await event.answer()
        elif self.warnings.allow(user.id):
            await event.answer("🐢 Слишком быстро. Подожди несколько секунд.")
