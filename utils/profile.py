from aiogram import html
from aiogram.enums import ChatType
from aiogram.types import Chat, InlineKeyboardMarkup

from config import config
from database.models import User
from keyboards.inline import get_profile_kb
from utils.access import is_admin

ADMIN_BADGE = "\n<b><i>👮🏻 Пользователь является администратором сообщества.</i></b>"
HIDDEN_NOTICE = "🙈 Пользователь предпочёл скрыть информацию о себе."


async def can_view_profile(user: User, viewer_id: int, chat: Chat) -> bool:
    if not user.is_hidden:
        return True
    if chat.id == config.MODERATION_CHAT_ID:
        return await is_admin(viewer_id)
    return chat.type == ChatType.PRIVATE and (viewer_id == user.user_id or await is_admin(viewer_id))


def full_profile_text(user: User) -> str:
    username = f"@{html.quote(user.username)}" if user.username else "Не указано"
    text = (
        f"👤 <b>ПРОФИЛЬ ПОЛЬЗОВАТЕЛЯ {html.quote(user.full_name)}</b>\n"
        f"➖➖➖➖➖➖➖➖\n"
        f"🆔 <b>ID:</b> {user.user_id}\n"
        f"🏷 <b>Юзернейм:</b> {username}\n"
        f"📝 <b>О себе:</b> {html.quote(user.description or 'Не указано')}\n"
        f"➖➖➖➖➖➖➖➖\n"
        f"📅 <b>Регистрация:</b> {user.created_at.strftime('%d.%m.%Y')}"
    )
    if user.is_admin:
        text += ADMIN_BADGE
    if user.is_hidden:
        text += "\n<b><i>🙈 Профиль скрыт от других пользователей.</i></b>"
    return text


async def profile_view(user: User, viewer_id: int, chat: Chat) -> tuple[str, InlineKeyboardMarkup | None]:
    if not await can_view_profile(user, viewer_id, chat):
        badge = ADMIN_BADGE if user.is_admin else ""
        return f"👤 <b>{html.quote(user.full_name)}</b>{badge}\n<b><i>{HIDDEN_NOTICE}</i></b>", None

    return full_profile_text(user), get_profile_kb(
        target_user_id=user.user_id,
        target_is_admin=user.is_admin,
        viewer_id=viewer_id
    )
