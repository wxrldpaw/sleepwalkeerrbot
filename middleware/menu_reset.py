from aiogram import BaseMiddleware
from aiogram.types import Message

from keyboards.reply import MENU_BUTTONS
from utils.drafts import discard_draft
from utils.post_locks import release


class MenuResetMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Message, data):
        text = event.text or ""
        if data.get("raw_state") and (text.startswith("/") or text in MENU_BUTTONS):
            await discard_draft(data["state"])
            mod_post_id = (await data["state"].get_data()).get("mod_post_id")
            if mod_post_id and event.from_user:
                release(mod_post_id, event.from_user.id)
            await data["state"].clear()
            data["raw_state"] = None
        return await handler(event, data)
