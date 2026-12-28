import logging
from collections.abc import Awaitable
from datetime import datetime

from aiogram import Bot, html
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramNetworkError
from aiogram.types import InlineKeyboardMarkup, Message, User as TelegramUser

from config import config
from database.core import async_session_maker
from database.models import BanLog, ModLog, User
from keyboards.inline import get_post_link_kb, get_reply_to_moder_kb
from utils.admin_utils import refresh_card
from utils.channel_utils import send_post_to_channel
from utils.post_service import get_post, transition
from utils.reachability import set_bot_blocked
from utils.text import MAX_POST_CAPTION, tg_len

logger = logging.getLogger(__name__)


async def log_action(
    action: str,
    admin: TelegramUser | None,
    user_id: int | None = None,
    post_id: int | None = None,
    details: str | None = None
) -> None:
    async with async_session_maker() as session:
        session.add(ModLog(
            action=action,
            admin_id=admin.id if admin else None,
            admin_name=admin.full_name if admin else None,
            user_id=user_id,
            post_id=post_id,
            details=details
        ))
        await session.commit()


async def deliver(user_id: int, request: Awaitable) -> bool:
    try:
        await request
        return True
    except TelegramForbiddenError as e:
        logger.info("Пользователь %s недоступен: %s", user_id, e)
        await set_bot_blocked(user_id, True)
        return False
    except TelegramAPIError as e:
        logger.info("Сообщение пользователю %s не доставлено: %s", user_id, e)
        return False


async def notify_user(bot: Bot, user_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> bool:
    return await deliver(user_id, bot.send_message(user_id, text, reply_markup=reply_markup))


async def publish_post(bot: Bot, post_id: int, admin: TelegramUser | None = None) -> str | None:
    post, author = await get_post(post_id)
    if not post or not author:
        return "Пост не найден"

    previous_status = post.status
    if previous_status not in ("pending", "scheduled") or not await transition(
        post_id, (previous_status,), "publishing"
    ):
        return "Пост уже обработан"

    try:
        post, author = await get_post(post_id)
        channel_message_id = await send_post_to_channel(bot, post, author)
    except Exception as e:
        logger.exception("Пост #%s не опубликован", post_id)
        await transition(post_id, ("publishing",), previous_status)
        if isinstance(e, TelegramNetworkError):
            return "Telegram не ответил. Проверь канал: пост мог всё-таки выйти."
        return f"Ошибка отправки в канал: {e}"

    await transition(
        post_id, ("publishing",), "approved",
        channel_message_id=channel_message_id,
        published_at=datetime.utcnow(),
        scheduled_at=None
    )
    await log_action("approve", admin, post.user_id, post_id)
    await refresh_card(bot, post_id, admin.full_name if admin else None)
    await notify_user(
        bot, post.user_id,
        f"🎉 Ваш пост #{post_id} опубликован в канале!",
        get_post_link_kb(channel_message_id)
    )
    return None


async def reject_post(bot: Bot, post_id: int, admin: TelegramUser, reason: str | None = None) -> str | None:
    if not await transition(
        post_id, ("pending", "scheduled"), "rejected", reject_reason=reason, scheduled_at=None
    ):
        return "Пост уже обработан"

    post, _ = await get_post(post_id)
    await log_action("reject", admin, post.user_id, post_id, reason)
    await refresh_card(bot, post_id, admin.full_name)

    text = f"😔 Ваш пост #{post_id} был отклонен модератором."
    if reason:
        text += f"\n📝 Причина: {html.quote(reason)}"
    await notify_user(bot, post.user_id, text)
    return None


async def ban_user(
    bot: Bot, user_id: int, admin: TelegramUser, until: datetime | None, reason: str | None
) -> str | None:
    reason_text = reason or "Причина не указана"

    async with async_session_maker() as session:
        user = await session.get(User, user_id)
        if not user:
            return "Пользователь не найден в базе."
        if user.is_admin or user.user_id == config.ADMIN_ID:
            return "Админа забанить нельзя. Сначала главный админ должен снять с него права."
        if user.banned_reason is not None and (user.banned_until is None or user.banned_until > datetime.utcnow()):
            return "Пользователь уже находится в активном бане."

        user.banned_until = until
        user.banned_reason = reason_text
        session.add(BanLog(
            user_id=user.user_id,
            user_name=user.full_name,
            user_username=user.username,
            reason=reason_text,
            banned_until=until,
            banned_by_admin_id=admin.id,
            banned_by_admin_name=admin.full_name,
            banned_by_admin_username=admin.username
        ))
        await session.commit()

    term = f"до {until.strftime('%d.%m.%Y %H:%M')} UTC" if until else "навсегда"
    text = f"<b>⛔️ Вы были заблокированы в боте {term}.</b>"
    if reason:
        text += f"\n📝 Причина: {html.quote(reason)}"
    text += "\n\nХотите обжаловать блокировку? Свяжитесь с администратором — актуальный контакт находится в описании канала."
    await notify_user(bot, user_id, text)
    return None


async def send_admin_reply(
    bot: Bot, message: Message, target_id: int, reply_text: str, media_ids: list[int]
) -> None:
    async with async_session_maker() as session:
        user = await session.get(User, target_id)

    if not user:
        await message.answer("<b>❌ Пользователь с таким ID не найден в базе.</b>")
        return

    text = "📨 <b>Сообщение от администратора:</b>\n"
    if reply_text:
        text += f"<blockquote>{html.quote(reply_text)}</blockquote>\n"
    text += "\n<i>👇🏻 Чтобы ответить, воспользуйся кнопкой ниже.</i>"

    if len(media_ids) == 1 and tg_len(reply_text) <= MAX_POST_CAPTION:
        delivered = await deliver(target_id, bot.copy_message(
            target_id, message.chat.id, media_ids[0], caption=text, reply_markup=get_reply_to_moder_kb()
        ))
    else:
        delivered = not media_ids or await deliver(target_id, bot.copy_messages(
            target_id, message.chat.id, media_ids, remove_caption=True
        ))
        delivered = delivered and await notify_user(bot, target_id, text, get_reply_to_moder_kb())

    if delivered:
        await message.answer(
            f"<i>✅ Сообщение отправлено пользователю <a href='tg://user?id={target_id}'>{html.quote(user.full_name)}</a>.</i>"
        )
    else:
        await message.answer("❌ Не удалось отправить сообщение (юзер заблокировал бота или текст слишком длинный).")
