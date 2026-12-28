from aiogram import Bot
from aiogram.types import InputMediaPhoto, InputMediaVideo, InputMediaDocument, Message
from aiogram import html

from config import config
from database.models import Post, User
from utils.text import MAX_SIGNATURE_NAME, cut

INPUT_MEDIA = {
    "photo": InputMediaPhoto,
    "video": InputMediaVideo,
    "document": InputMediaDocument,
}


def post_caption_html(post: Post) -> str:
    return post.caption_html or html.quote(post.caption or "")


def build_channel_caption(post: Post, author: User) -> str:
    name = html.quote(cut(author.full_name, MAX_SIGNATURE_NAME))
    if config.BOT_USERNAME:
        name = f"<a href='https://t.me/{config.BOT_USERNAME}?start=post_{post.id}'>{name}</a>"
    return f"{post_caption_html(post)}\n👤{name}"


async def send_media_messages(
    bot: Bot, chat_id: int, media: list[dict], caption: str | None = None, request_timeout: int | None = None
) -> list[Message]:
    if len(media) == 1:
        item = media[0]
        file = item.get("upload") or item["file_id"]
        options = {"caption": caption, "request_timeout": request_timeout, **item.get("options", {})}
        if item["type"] != "document":
            options["has_spoiler"] = item.get("spoiler") or None
        match item["type"]:
            case "photo":
                return [await bot.send_photo(chat_id, file, **options)]
            case "video":
                return [await bot.send_video(chat_id, file, **options)]
            case "animation":
                return [await bot.send_animation(chat_id, file, **options)]
            case _:
                return [await bot.send_document(chat_id, file, **options)]

    group = []
    for index, item in enumerate(media):
        options = dict(item.get("options", {}))
        if item.get("spoiler") and item["type"] != "document":
            options["has_spoiler"] = True
        group.append(INPUT_MEDIA[item["type"]](
            media=item.get("upload") or item["file_id"],
            caption=caption if index == 0 else None,
            **options
        ))
    return await bot.send_media_group(chat_id=chat_id, media=group, request_timeout=request_timeout)


async def send_media(bot: Bot, chat_id: int, media: list[dict], caption: str | None = None) -> int:
    messages = await send_media_messages(bot, chat_id, media, caption)
    return messages[0].message_id


async def send_post(bot: Bot, chat_id: int, post: Post, author: User) -> int:
    caption = build_channel_caption(post, author)
    if post.media_content:
        return await send_media(bot, chat_id, post.media_content, caption)

    message = await bot.send_message(chat_id=chat_id, text=caption)
    return message.message_id


async def send_post_to_channel(bot: Bot, post: Post, author: User) -> int:
    return await send_post(bot, config.CHANNEL_ID, post, author)
