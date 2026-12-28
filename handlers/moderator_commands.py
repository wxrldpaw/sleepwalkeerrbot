import math

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import func, select

from config import config
from database.core import async_session_maker
from database.models import Post, User
from handlers.moderation import CanModerate
from keyboards.inline import QueueCallback
from utils.admin_utils import send_post_to_moderation
from utils.post_locks import acquire, busy_text, holder, release
from utils.post_service import get_post
from utils.text import cut, cut_alert
from utils.timefmt import format_local

router = Router()
router.message.filter(F.chat.id == config.MODERATION_CHAT_ID)

QUEUE_PAGE = 6
LIST_LIMIT = 15
FOREIGN_MENU = "Это меню открыл другой модератор. Открой своё: /queue"

_sending: set[int] = set()


async def queue_view(owner_id: int, page: int) -> tuple[str, InlineKeyboardMarkup | None]:
    async with async_session_maker() as session:
        total = await session.scalar(select(func.count(Post.id)).where(Post.status == "pending"))
        pages = max(1, math.ceil(total / QUEUE_PAGE))
        page = max(1, min(page, pages))
        pending = (await session.execute(
            select(Post, User.full_name)
            .join(User, User.user_id == Post.user_id)
            .where(Post.status == "pending")
            .order_by(Post.id)
            .offset((page - 1) * QUEUE_PAGE)
            .limit(QUEUE_PAGE)
        )).all()
        scheduled = list(await session.scalars(
            select(Post).where(Post.status == "scheduled").order_by(Post.scheduled_at).limit(LIST_LIMIT)
        ))

    lines = [f"<b>⏳ Ждут решения: {total}</b>"]
    if pending:
        lines.append("<i>Выбери пост, и я пришлю его карточку.</i>")
    lines.append("\n<b>🕓 Запланированы:</b>" if scheduled else "\n<i>Запланированных постов нет.</i>")
    lines += [f"#post_{post.id} · выйдет {format_local(post.scheduled_at)}" for post in scheduled]
    if not pending:
        return "\n".join(lines), None

    def button(text: str, action: str, target_page: int, post_id: int = 0) -> InlineKeyboardButton:
        data = QueueCallback(action=action, owner_id=owner_id, page=target_page, post_id=post_id)
        return InlineKeyboardButton(text=text, callback_data=data.pack())

    rows = []
    for post, name in pending:
        lock = holder(post.id)
        mark = "🔒 " if lock and lock.user_id != owner_id else ""
        title = f"{mark}#{post.id} · {post.created_at:%d.%m} · 📎{len(post.media_content)} · {cut(name, 25)}"
        rows.append([button(title, "send", page, post.id)])
    if pages > 1:
        rows.append([
            button("⬅️", "page", page - 1 if page > 1 else pages),
            button(f"{page}/{pages}", "page", page),
            button("➡️", "page", page + 1 if page < pages else 1),
        ])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def show_queue(query: CallbackQuery, callback_data: QueueCallback, bot: Bot) -> None:
    text, keyboard = await queue_view(callback_data.owner_id, callback_data.page)
    try:
        await bot.edit_message_text(
            text, chat_id=query.message.chat.id, message_id=query.message.message_id, reply_markup=keyboard
        )
    except TelegramBadRequest:
        pass


@router.message(Command("queue"))
async def cmd_queue(message: Message):
    text, keyboard = await queue_view(message.from_user.id, 1)
    await message.answer(text, reply_markup=keyboard)


@router.callback_query(QueueCallback.filter(), ~CanModerate())
async def deny_queue(query: CallbackQuery):
    await query.answer("⛔ Модерировать посты могут только админы.", show_alert=True)


@router.callback_query(QueueCallback.filter(F.action == "page"))
async def turn_queue_page(query: CallbackQuery, callback_data: QueueCallback, bot: Bot):
    if callback_data.owner_id != query.from_user.id:
        await query.answer(FOREIGN_MENU, show_alert=True)
        return
    await show_queue(query, callback_data, bot)
    await query.answer()


@router.callback_query(QueueCallback.filter(F.action == "send"))
async def send_queue_card(query: CallbackQuery, callback_data: QueueCallback, bot: Bot):
    if callback_data.owner_id != query.from_user.id:
        await query.answer(FOREIGN_MENU, show_alert=True)
        return

    post_id = callback_data.post_id
    if post_id in _sending:
        await query.answer()
        return

    _sending.add(post_id)
    try:
        await deliver_card(query, callback_data, bot)
    finally:
        _sending.discard(post_id)


async def deliver_card(query: CallbackQuery, callback_data: QueueCallback, bot: Bot) -> None:
    post_id = callback_data.post_id
    post, _ = await get_post(post_id)
    if not post or post.status != "pending":
        await query.answer("Пост уже обработан", show_alert=True)
        await show_queue(query, callback_data, bot)
        return
    if not acquire(post_id, query.from_user):
        await query.answer(cut_alert(busy_text(post_id)), show_alert=True)
        return

    await query.answer()
    if not await send_post_to_moderation(bot, post_id):
        release(post_id, query.from_user.id)
        await bot.send_message(config.MODERATION_CHAT_ID, f"⚠️ Не удалось прислать пост #post_{post_id}.")
        return
    if post.moderation_message_id:
        try:
            await bot.edit_message_reply_markup(
                chat_id=config.MODERATION_CHAT_ID, message_id=post.moderation_message_id, reply_markup=None
            )
        except TelegramBadRequest:
            pass


@router.callback_query(F.data.startswith("resend_"))
async def outdated_queue(query: CallbackQuery):
    await query.answer("Это меню устарело. Открой новое: /queue", show_alert=True)
