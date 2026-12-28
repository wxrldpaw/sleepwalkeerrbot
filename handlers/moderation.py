from datetime import datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter
from aiogram.types import CallbackQuery

from config import config
from keyboards.inline import AdminCallback, get_ban_keyboard, get_card_keyboard, get_reject_keyboard
from utils.access import is_admin
from utils.admin_utils import refresh_card, remember_card
from utils.moderation import ban_user, log_action, notify_user, publish_post, reject_post
from utils.post_locks import acquire, busy_text, release
from utils.post_service import get_post, transition
from utils.schedule import POSTPONED_TEXT, schedule_post
from utils.text import cut, cut_alert

router = Router()

BAN_TERMS = {"ban_1d": 1, "ban_7d": 7, "ban_30d": 30, "ban_perm": None, "confirm_ban": None}
KEEP_LOCK = {"reject", "ban_menu", "profile"}
REJECT_REASONS = {
    "rej_none": None,
    "rej_nsfw": "NSFW или провокационный контент.",
    "rej_dup": "Такой пост уже был.",
    "rej_quality": "Извините, ваш пост или фото низкого качества.",
}


class CanModerate(BaseFilter):
    async def __call__(self, query: CallbackQuery) -> bool:
        return (
            query.message is not None
            and query.message.chat.id == config.MODERATION_CHAT_ID
            and await is_admin(query.from_user.id)
        )


@router.callback_query(AdminCallback.filter(), ~CanModerate())
async def deny_moderation(query: CallbackQuery):
    await query.answer("⛔ Модерировать посты могут только админы.", show_alert=True)


class IsBusy(BaseFilter):
    async def __call__(self, query: CallbackQuery, callback_data: AdminCallback) -> bool:
        return not acquire(callback_data.post_id, query.from_user)


@router.callback_query.middleware()
async def release_after_decision(handler, query: CallbackQuery, data: dict):
    try:
        return await handler(query, data)
    finally:
        callback_data = data.get("callback_data")
        if isinstance(callback_data, AdminCallback) and callback_data.action not in KEEP_LOCK:
            release(callback_data.post_id, query.from_user.id)


@router.callback_query(AdminCallback.filter(F.action != "profile"), IsBusy())
async def deny_busy_post(query: CallbackQuery, callback_data: AdminCallback):
    await query.answer(cut_alert(busy_text(callback_data.post_id)), show_alert=True)


@router.callback_query(AdminCallback.filter(F.action == "profile"))
async def admin_profile_handler(query: CallbackQuery, callback_data: AdminCallback):
    post, author = await get_post(callback_data.post_id)
    if not post or not author:
        await query.answer("Пост не найден", show_alert=True)
        return

    hidden = "🙈 Профиль скрыт\n" if author.is_hidden else ""
    await query.answer(cut_alert(
        f"🆔 {author.user_id}\n"
        f"👤 {cut(author.full_name, 40)}\n"
        f"🔗 {'@' + author.username if author.username else 'нет юзернейма'}\n"
        f"📅 {author.created_at.strftime('%d.%m.%Y')}\n"
        f"{hidden}"
        f"📝 {author.description or 'Не указано'}"
    ), show_alert=True)


@router.callback_query(AdminCallback.filter(F.action == "approve"))
async def admin_approve_handler(query: CallbackQuery, callback_data: AdminCallback, bot: Bot):
    await remember_card(callback_data.post_id, query.message.message_id)
    error = await publish_post(bot, callback_data.post_id, query.from_user)
    await query.answer(cut_alert(error) if error else None, show_alert=bool(error))


@router.callback_query(AdminCallback.filter(F.action == "queue"))
async def admin_queue_handler(query: CallbackQuery, callback_data: AdminCallback, bot: Bot):
    await remember_card(callback_data.post_id, query.message.message_id)
    _, error = await schedule_post(bot, callback_data.post_id, query.from_user)
    await query.answer(error, show_alert=bool(error))


@router.callback_query(AdminCallback.filter(F.action == "unqueue"))
async def admin_unqueue_handler(query: CallbackQuery, callback_data: AdminCallback, bot: Bot):
    post_id = callback_data.post_id
    if not await transition(post_id, ("scheduled",), "pending", scheduled_at=None):
        await query.answer("Поста уже нет в очереди", show_alert=True)
        return

    post, _ = await get_post(post_id)
    await log_action("unqueue", query.from_user, post.user_id, post_id)
    await remember_card(post_id, query.message.message_id)
    await refresh_card(bot, post_id)
    await notify_user(bot, post.user_id, POSTPONED_TEXT.format(post_id=post_id))
    await query.answer()


@router.callback_query(AdminCallback.filter(F.action == "reject"))
async def admin_reject_menu(query: CallbackQuery, callback_data: AdminCallback, bot: Bot):
    await bot.edit_message_reply_markup(
        chat_id=query.message.chat.id,
        message_id=query.message.message_id,
        reply_markup=get_reject_keyboard(callback_data.post_id)
    )
    await query.answer()


@router.callback_query(AdminCallback.filter(F.action.in_(REJECT_REASONS)))
async def admin_reject_handler(query: CallbackQuery, callback_data: AdminCallback, bot: Bot):
    await remember_card(callback_data.post_id, query.message.message_id)
    error = await reject_post(bot, callback_data.post_id, query.from_user, REJECT_REASONS[callback_data.action])
    await query.answer(error, show_alert=bool(error))


@router.callback_query(AdminCallback.filter(F.action == "ban_menu"))
async def admin_ban_menu(query: CallbackQuery, callback_data: AdminCallback, bot: Bot):
    await bot.edit_message_reply_markup(
        chat_id=query.message.chat.id,
        message_id=query.message.message_id,
        reply_markup=get_ban_keyboard(callback_data.post_id)
    )
    await query.answer()


@router.callback_query(AdminCallback.filter(F.action.in_({"back", "cancel_ban"})))
async def admin_back_to_card(query: CallbackQuery, callback_data: AdminCallback, bot: Bot):
    post, _ = await get_post(callback_data.post_id)
    await bot.edit_message_reply_markup(
        chat_id=query.message.chat.id,
        message_id=query.message.message_id,
        reply_markup=get_card_keyboard(post) if post else None
    )
    await query.answer()


@router.callback_query(AdminCallback.filter(F.action.in_(BAN_TERMS)))
async def admin_ban_execute(query: CallbackQuery, callback_data: AdminCallback, bot: Bot):
    post_id = callback_data.post_id
    post, _ = await get_post(post_id)
    if not post:
        await query.answer("♿ Пост не найден", show_alert=True)
        return

    days = BAN_TERMS[callback_data.action]
    until = datetime.utcnow() + timedelta(days=days) if days else None
    error = await ban_user(bot, post.user_id, query.from_user, until, f"Пост #post_{post_id}")
    if error:
        await query.answer(cut_alert(error), show_alert=True)
        return

    await remember_card(post_id, query.message.message_id)
    if await reject_post(bot, post_id, query.from_user, "Автор заблокирован"):
        await refresh_card(bot, post_id)
    await query.answer(f"🔨 Автор забанен {f'на {days} дн.' if days else 'навсегда'}", show_alert=True)
