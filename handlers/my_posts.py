import logging

from aiogram import Bot, F, Router, html
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, ReplyParameters

from config import config
from database.models import Post, User
from handlers.user_profile import FOREIGN_MENU, is_foreign_menu
from keyboards.inline import MyPostCallback, get_post_link
from utils.admin_utils import refresh_card
from utils.channel_utils import build_channel_caption, send_media_messages
from utils.menu import edit_menu
from utils.post_service import get_post, transition
from utils.profile import can_view_profile
from utils.timefmt import format_local

logger = logging.getLogger(__name__)
router = Router()


_opened: dict[tuple[int, int], list[int]] = {}
_opening: set[tuple[int, int]] = set()
MAX_OPENED = 1000


def describe(post: Post, is_own: bool) -> str:
    if not is_own:
        reactions = f" · ❤️ {post.reactions}" if post.reactions else ""
        return f"<b>📄 Пост #{post.id}</b>\n{format_local(post.published_at or post.created_at)}{reactions}"

    match post.status:
        case "scheduled":
            status = "🕓 В очереди на публикацию"
            if post.scheduled_at:
                status += f", выйдет {format_local(post.scheduled_at)}"
        case "approved":
            status = "🟢 Опубликован"
            if post.reactions:
                status += f"\n❤️ Реакций: {post.reactions}"
        case "rejected":
            status = "🔴 Отклонён"
            if post.reject_reason:
                status += f"\n📝 Причина: {html.quote(post.reject_reason)}"
        case "withdrawn":
            status = "↩️ Отозван тобой"
        case _:
            status = "⏳ На проверке у модераторов"

    return (
        f"<b>📄 Пост #{post.id}</b>\n"
        f"Отправлен {format_local(post.created_at)}, файлов: {len(post.media_content)}\n\n"
        f"{status}"
    )


def post_keyboard(post: Post, is_own: bool) -> InlineKeyboardMarkup:
    rows = []
    if is_own and post.status in ("pending", "scheduled"):
        rows.append([InlineKeyboardButton(
            text="🗑 Отозвать пост", callback_data=MyPostCallback(action="withdraw", post_id=post.id).pack()
        )])
    link = get_post_link(post.channel_message_id)
    if link:
        rows.append([InlineKeyboardButton(text="↗️ Перейти к посту", url=link)])
    rows.append([InlineKeyboardButton(
        text="✖️ Закрыть", callback_data=MyPostCallback(action="close", post_id=post.id).pack()
    )])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def close_preview(bot: Bot, key: tuple[int, int]) -> None:
    message_ids = _opened.pop(key, None)
    if not message_ids:
        return
    try:
        await bot.delete_messages(key[0], message_ids)
    except TelegramAPIError as e:
        logger.info("Предпросмотр не удалён: %s", e)


async def open_preview(bot: Bot, key: tuple[int, int], post: Post, author: User, is_own: bool) -> None:
    chat_id = key[0]
    await close_preview(bot, key)

    message_ids = []
    text = describe(post, is_own)
    try:
        caption = build_channel_caption(post, author)
        if post.media_content:
            sent = await send_media_messages(bot, chat_id, post.media_content, caption)
        else:
            sent = [await bot.send_message(chat_id, caption)]
        message_ids = [message.message_id for message in sent]
    except TelegramAPIError:
        logger.exception("Предпросмотр поста #%s не отправлен", post.id)
        text += "\n\n<i>⚠️ Не получилось показать медиа.</i>"

    controls = await bot.send_message(chat_id, text, reply_markup=post_keyboard(post, is_own))
    if len(_opened) >= MAX_OPENED:
        del _opened[next(iter(_opened))]
    _opened[key] = [*message_ids, controls.message_id]


@router.callback_query(MyPostCallback.filter(F.action == "view"))
async def preview_post(query: CallbackQuery, callback_data: MyPostCallback, bot: Bot):
    if is_foreign_menu(query):
        await query.answer(FOREIGN_MENU, show_alert=True)
        return

    key = (query.message.chat.id, query.from_user.id)
    if key in _opening:
        await query.answer()
        return

    _opening.add(key)
    try:
        await show_preview(query, callback_data.post_id, bot, key)
    finally:
        _opening.discard(key)


async def show_preview(query: CallbackQuery, post_id: int, bot: Bot, key: tuple[int, int]) -> None:
    chat = query.message.chat
    post, author = await get_post(post_id)
    is_own = bool(post) and post.user_id == query.from_user.id and chat.type == "private"
    can_view = bool(post and author) and (
        post.status != "draft" if is_own
        else post.status == "approved" and await can_view_profile(author, query.from_user.id, chat)
    )
    if not can_view or (chat.type != "private" and chat.id != config.MODERATION_CHAT_ID):
        await query.answer("Пост не найден", show_alert=True)
        return

    await query.answer()
    await open_preview(bot, key, post, author, is_own)


@router.callback_query(MyPostCallback.filter(F.action == "close"))
async def close_post(query: CallbackQuery, bot: Bot):
    key = (query.message.chat.id, query.from_user.id)
    if query.message.message_id in _opened.get(key, []):
        await close_preview(bot, key)
    elif query.message.chat.type == "private" or not any(
        chat_id == key[0] and query.message.message_id in ids for (chat_id, _), ids in _opened.items()
    ):
        try:
            await bot.delete_message(query.message.chat.id, query.message.message_id)
        except TelegramAPIError as e:
            logger.info("Сообщение не удалено: %s", e)
    else:
        await query.answer(FOREIGN_MENU, show_alert=True)
        return
    await query.answer()


async def report_withdrawal(bot: Bot, post: Post) -> None:
    card = None
    if post.moderation_message_id:
        card = ReplyParameters(message_id=post.moderation_message_id, allow_sending_without_reply=True)
    try:
        await bot.send_message(
            config.MODERATION_CHAT_ID,
            f"↩️ Автор отозвал пост #post_{post.id}. Опубликовать его уже нельзя.",
            reply_parameters=card
        )
    except TelegramAPIError as e:
        logger.warning("Модераторы не узнали об отзыве поста #%s: %s", post.id, e)


@router.callback_query(MyPostCallback.filter(F.action == "withdraw"))
async def withdraw_post(query: CallbackQuery, callback_data: MyPostCallback, bot: Bot):
    post, _ = await get_post(callback_data.post_id)
    if not post or post.user_id != query.from_user.id or post.status == "draft":
        await query.answer("Пост не найден", show_alert=True)
        return

    error = None
    if await transition(post.id, ("pending", "scheduled"), "withdrawn", scheduled_at=None):
        await refresh_card(bot, post.id)
        await report_withdrawal(bot, post)
    else:
        error = "Поздно: пост уже обработан"
    post, _ = await get_post(post.id)

    try:
        await edit_menu(query, describe(post, True), post_keyboard(post, True))
    except TelegramBadRequest:
        pass
    await query.answer(error, show_alert=bool(error))
