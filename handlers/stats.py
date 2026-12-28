from datetime import datetime, timezone

from aiogram import Bot, F, Router, html
from aiogram.filters import BaseFilter, Command, CommandObject
from aiogram.types import Message, MessageReactionCountUpdated
from sqlalchemy import func, select, update

from config import config
from database.core import async_session_maker
from database.models import Post, User
from keyboards.inline import get_post_link, get_post_link_kb
from utils.access import is_admin
from utils.moderation import notify_user
from utils.text import parse_user_id
from utils.timefmt import LOCAL_TZ

router = Router()

TOP_SIZE = 10
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}
REACTION_MILESTONES = (5, 10, 25, 50, 100, 250, 500, 1000, 5000, 10000)


class IsModerator(BaseFilter):
    async def __call__(self, message: Message) -> bool:
        return (
            message.from_user is not None
            and (message.chat.type == "private" or message.chat.id == config.MODERATION_CHAT_ID)
            and await is_admin(message.from_user.id)
        )


@router.message(Command("stats", "top"), ~IsModerator())
async def deny_stats(message: Message):
    if message.chat.type == "private" or message.chat.id == config.MODERATION_CHAT_ID:
        await message.answer("<b>⛔️ Ты не можешь использовать эту команду.</b>")


@router.message(Command("stats"))
async def cmd_stats(message: Message, command: CommandObject):
    user_id = parse_user_id(command.args) if command.args else message.from_user.id
    if user_id is None:
        await message.answer("<b>⚠️ Использование:</b> <code>/stats [ID]</code>")
        return

    own = Post.user_id == user_id
    async with async_session_maker() as session:
        user = await session.get(User, user_id)
        if not user:
            await message.answer("<b>❌ Пользователь с таким ID не найден в базе.</b>")
            return

        counts = dict((await session.execute(
            select(Post.status, func.count()).where(own, Post.status != "draft").group_by(Post.status)
        )).all())
        reactions = await session.scalar(select(func.coalesce(func.sum(Post.reactions), 0)).where(own))
        best = await session.scalar(
            select(Post).where(own, Post.status == "approved", Post.reactions > 0)
            .order_by(Post.reactions.desc(), Post.id.desc()).limit(1)
        )

    approved, rejected = counts.get("approved", 0), counts.get("rejected", 0)
    text = (
        f"<b>📊 СТАТИСТИКА: {html.quote(user.full_name)}</b>\n"
        f"➖➖➖➖➖➖➖➖\n"
        f"🟢 Опубликовано: {approved}\n"
        f"🔴 Отклонено: {rejected}\n"
        f"⏳ Ждут: {sum(counts.get(status, 0) for status in ('pending', 'scheduled', 'publishing'))}\n"
        f"❤️ Реакций: {reactions}"
    )
    if approved + rejected:
        text += f"\n🎯 Одобряют: {approved / (approved + rejected):.0%}"
    if best:
        link = get_post_link(best.channel_message_id)
        title = f"<a href='{link}'>#{best.id}</a>" if link else f"#{best.id}"
        text += f"\n🏅 Лучший пост: {title} ({best.reactions} ❤️)"
    await message.answer(text)


@router.message(Command("top"))
async def cmd_top(message: Message):
    month_start = datetime.now(LOCAL_TZ).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_start_utc = month_start.astimezone(timezone.utc).replace(tzinfo=None)
    posts_count, reactions = func.count(Post.id), func.sum(Post.reactions)

    async with async_session_maker() as session:
        rows = (await session.execute(
            select(User.full_name, posts_count, reactions)
            .join(Post, Post.user_id == User.user_id)
            .where(Post.status == "approved", func.coalesce(Post.published_at, Post.created_at) >= month_start_utc)
            .group_by(User.user_id)
            .order_by(posts_count.desc(), reactions.desc())
            .limit(TOP_SIZE)
        )).all()

    if not rows:
        await message.answer("<i>🏆 В этом месяце постов ещё не было.</i>")
        return

    lines = [
        f"{MEDALS.get(place, f'{place}.')} {html.quote(name)} — постов: {posts}, ❤️ {hearts}"
        for place, (name, posts, hearts) in enumerate(rows, start=1)
    ]
    await message.answer("<b>🏆 ТОП АВТОРОВ МЕСЯЦА</b>\n➖➖➖➖➖➖➖➖\n" + "\n".join(lines))


@router.message_reaction_count(F.chat.id == config.CHANNEL_ID)
async def on_reactions(event: MessageReactionCountUpdated, bot: Bot):
    total = sum(reaction.total_count for reaction in event.reactions)
    milestone = max((value for value in REACTION_MILESTONES if value <= total), default=0)

    async with async_session_maker() as session:
        post = await session.scalar(select(Post).where(Post.channel_message_id == event.message_id))
        if not post:
            return
        await session.execute(update(Post).where(Post.id == post.id).values(reactions=total))
        reached = await session.execute(
            update(Post)
            .where(Post.id == post.id, Post.reactions_notified < milestone)
            .values(reactions_notified=milestone)
        )
        await session.commit()

    if reached.rowcount:
        await notify_user(
            bot, post.user_id,
            f"❤️ Твой пост #{post.id} собрал уже {total} реакций!",
            get_post_link_kb(post.channel_message_id)
        )
