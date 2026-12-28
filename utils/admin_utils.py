import logging
from collections.abc import Awaitable, Callable

from aiogram import Bot, html
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ReplyParameters

from config import config
from database.core import async_session_maker
from database.models import Post, User
from keyboards.inline import get_card_keyboard
from utils.channel_utils import post_caption_html, send_media
from utils.duplicates import find_duplicates, save_fingerprints
from utils.post_service import get_post
from utils.text import cut
from utils.timefmt import format_local

logger = logging.getLogger(__name__)

Progress = Callable[[int, str], Awaitable[None]]

STATUS_FOOTERS = {
    "rejected": "🔴 <b>ОТКЛОНЕНО</b>",
    "approved": "🟢 <b>ОПУБЛИКОВАНО</b>",
    "withdrawn": "↩️ <b>ОТОЗВАНО автором</b>",
}


async def build_card_text(post: Post, author: User, admin_name: str | None = None) -> str:
    username = f"@{author.username}" if author.username else "нет юзернейма"
    caption = post_caption_html(post)
    if post.caption and len(post.caption) > 1500:
        caption = html.quote(cut(post.caption, 1500))

    text = (
        f"<b>📝 НОВАЯ ПРЕДЛОЖКА!</b> #post_{post.id}\n\n"
        f"🆔 <b>ID:</b> <code>{author.user_id}</code>\n"
        f"👤 <b>Юзер:</b> {html.quote(author.full_name)} ({html.quote(username)})\n"
        f"📱 <b>Описание юзера:</b> {html.quote(author.description or 'Не указано')}\n"
        f"📅 <b>Регистрация:</b> {author.created_at.strftime('%d.%m.%Y')}\n"
        f"➖➖➖➖➖➖➖➖\n"
        f"📄 <b>Текст поста:</b>\n{caption or '(Без текста)'}"
    )

    same, similar = await find_duplicates(post.id)
    if same:
        text += "\n\n♻️ <b>Эти файлы уже присылали:</b> " + ", ".join(f"#post_{i}" for i in same[-5:])
    if similar:
        text += "\n\n🔍 <b>Похоже на:</b> " + ", ".join(f"#post_{i}" for i in similar[-5:])

    footer = STATUS_FOOTERS.get(post.status)
    if post.status == "scheduled" and post.scheduled_at:
        text += f"\n\n🕓 <b>В ОЧЕРЕДИ:</b> {format_local(post.scheduled_at)}"
    elif footer:
        text += f"\n\n{footer}"
        if admin_name:
            text += f" администратором {html.quote(admin_name)}"
        if post.status == "rejected" and post.reject_reason:
            text += f"\n📝 Причина: {html.quote(post.reject_reason)}"
    return text


async def skip_progress(done: int, stage: str) -> None:
    pass


async def send_post_to_moderation(bot: Bot, post_id: int, progress: Progress = skip_progress) -> bool:
    post, author = await get_post(post_id)
    if not post or not author:
        return False

    async def on_file(index: int) -> None:
        await progress(index, "Обрабатываю медиа")

    await save_fingerprints(bot, post, on_file)

    try:
        reply_to = None
        if post.media_content:
            await progress(len(post.media_content), "Передаю модераторам")
            media_message_id = await send_media(bot, config.MODERATION_CHAT_ID, post.media_content)
            reply_to = ReplyParameters(message_id=media_message_id, allow_sending_without_reply=True)

        card = await bot.send_message(
            chat_id=config.MODERATION_CHAT_ID,
            text=await build_card_text(post, author),
            reply_markup=get_card_keyboard(post),
            reply_parameters=reply_to
        )
    except TelegramAPIError:
        logger.exception("Пост #%s не доставлен модераторам", post_id)
        return False

    await remember_card(post_id, card.message_id)
    return True


async def remember_card(post_id: int, message_id: int) -> None:
    async with async_session_maker() as session:
        post = await session.get(Post, post_id)
        if post and post.moderation_message_id != message_id:
            post.moderation_message_id = message_id
            await session.commit()


async def refresh_card(bot: Bot, post_id: int, admin_name: str | None = None) -> None:
    post, author = await get_post(post_id)
    if not post or not author or not post.moderation_message_id:
        return
    try:
        await bot.edit_message_text(
            chat_id=config.MODERATION_CHAT_ID,
            message_id=post.moderation_message_id,
            text=await build_card_text(post, author, admin_name),
            reply_markup=get_card_keyboard(post)
        )
    except TelegramAPIError as e:
        logger.warning("Карточка поста #%s не обновлена: %s", post_id, e)
