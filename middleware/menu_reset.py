from aiogram import BaseMiddleware
from aiogram.types import Message

from keyboards.reply import MENU_BUTTONS
from utils.drafts import discard_draft


class MenuResetMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Message, data):
        text = event.text or ""
        if data.get("raw_state") and (text.startswith("/") or text in MENU_BUTTONS):
            await discard_draft(data["state"])
            await data["state"].clear()
            data["raw_state"] = None
        return await handler(event, data)
