import json
from datetime import datetime, timezone

from aiogram import Bot, html
from aiogram.types import BufferedInputFile
from sqlalchemy import select

from database.core import async_session_maker
from database.models import BanLog, Base, FsmState, MediaFingerprint, ModLog, Post, User
from keyboards.inline import get_post_link
from utils.timefmt import LOCAL_TZ

MAX_FILE_SIZE = 50 * 1024 * 1024


def _row(item: Base) -> dict:
    row = {}
    for column in item.__table__.columns:
        value = getattr(item, column.key)
        if isinstance(value, datetime):
            value = value.replace(tzinfo=timezone.utc).astimezone(LOCAL_TZ).isoformat(timespec="seconds")
        row[column.key] = value
    return row


async def collect_user_data(user_id: int) -> dict | None:
    async with async_session_maker() as session:
        user = await session.get(User, user_id)
        if not user:
            return None

        async def rows(statement) -> list[dict]:
            return [_row(item) for item in await session.scalars(statement)]

        posts = await rows(select(Post).where(Post.user_id == user_id).order_by(Post.id))
        fingerprints = await rows(
            select(MediaFingerprint)
            .join(Post, Post.id == MediaFingerprint.post_id)
            .where(Post.user_id == user_id)
            .order_by(MediaFingerprint.id)
        )
        states = await rows(select(FsmState).where(FsmState.key.contains(f":{user_id}:")))
        data = {
            "exported_at": datetime.now(LOCAL_TZ).isoformat(timespec="seconds"),
            "user": _row(user),
            "posts": posts,
            "bans": await rows(select(BanLog).where(BanLog.user_id == user_id).order_by(BanLog.id)),
            "moderation_log": await rows(select(ModLog).where(ModLog.user_id == user_id).order_by(ModLog.id)),
            "actions_as_admin": await rows(select(ModLog).where(ModLog.admin_id == user_id).order_by(ModLog.id)),
            "bans_as_admin": await rows(
                select(BanLog).where(BanLog.banned_by_admin_id == user_id).order_by(BanLog.id)
            ),
            "dialog_state": [state for state in states if state["key"].split(":")[2] == str(user_id)],
        }

    by_post = {}
    for item in fingerprints:
        by_post.setdefault(item["post_id"], []).append(item)
    for post in posts:
        post["link"] = get_post_link(post["channel_message_id"])
        post["fingerprints"] = by_post.get(post["id"], [])
    return data


async def send_user_export(bot: Bot, user_id: int, chat_id: int) -> bool:
    data = await collect_user_data(user_id)
    if data is None:
        return False

    content = json.dumps(data, ensure_ascii=False, indent=2).encode()
    if len(content) > MAX_FILE_SIZE:
        raise RuntimeError(f"Файл весит {len(content) / 1024 ** 2:.0f} МБ, а Telegram принимает до 50 МБ")

    await bot.send_document(
        chat_id,
        BufferedInputFile(content, filename=f"user_{user_id}_{datetime.now(LOCAL_TZ):%Y-%m-%d_%H-%M}.json"),
        caption=(
            f"👤 <b>Данные пользователя {html.quote(data['user']['full_name'])}</b>\n"
            f"🆔 <code>{user_id}</code>\n"
            f"📄 Постов: {len(data['posts'])}, банов: {len(data['bans'])}"
        )
    )
    return True
