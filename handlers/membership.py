from aiogram import F, Router
from aiogram.enums import ChatMemberStatus
from aiogram.types import ChatMemberUpdated

from utils.reachability import set_bot_blocked

router = Router()


@router.my_chat_member(F.chat.type == "private")
async def on_bot_blocked_changed(event: ChatMemberUpdated):
    await set_bot_blocked(event.chat.id, event.new_chat_member.status == ChatMemberStatus.KICKED)
