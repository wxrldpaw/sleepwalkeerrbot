import asyncio
import logging
from datetime import datetime, timedelta

from aiogram import Bot
from aiogram.types import User as TelegramUser
from sqlalchemy import func, select, update

from config import config
from database.core import async_session_maker
from database.models import Post
from utils.admin_utils import refresh_card
from utils.moderation import log_action, notify_user, publish_post
from utils.post_service import get_post, transition
from utils.timefmt import format_local

logger = logging.getLogger(__name__)

CHECK_INTERVAL = 30
POSTPONED_TEXT = "⏳ Публикация поста #{post_id} отложена: он снова на проверке у модераторов."
_slot_lock = asyncio.Lock()


async def next_slot() -> datetime:
    async with async_session_maker() as session:
        last_scheduled = await session.scalar(select(func.max(Post.scheduled_at)).where(Post.status == "scheduled"))
        last_published = await session.scalar(select(func.max(Post.published_at)))

    now = datetime.utcnow()
    interval = timedelta(minutes=config.POST_INTERVAL_MINUTES)
    return max([now] + [moment + interval for moment in (last_scheduled, last_published) if moment])


async def schedule_post(bot: Bot, post_id: int, admin: TelegramUser) -> tuple[datetime | None, str | None]:
    async with _slot_lock:
        slot = await next_slot()
        if not await transition(post_id, ("pending",), "scheduled", scheduled_at=slot):
            return None, "Пост уже обработан"

    post, _ = await get_post(post_id)
    await log_action("schedule", admin, post.user_id, post_id, format_local(slot))
    await refresh_card(bot, post_id)
    await notify_user(bot, post.user_id, f"✅ Ваш пост #{post_id} принят!\n🕓 Он выйдет {format_local(slot, with_zone=True)}.")
    return slot, None


async def publish_due(bot: Bot) -> None:
    now = datetime.utcnow()
    async with async_session_maker() as session:
        due = list(await session.scalars(
            select(Post.id)
            .where(Post.status == "scheduled", Post.scheduled_at <= now)
            .order_by(Post.scheduled_at, Post.id)
        ))
    if not due:
        return

    post_id = due.pop(0)
    error = await publish_post(bot, post_id)
    if error and await transition(post_id, ("scheduled",), "pending", scheduled_at=None):
        await refresh_card(bot, post_id)
        await notify_user(
            bot, config.MODERATION_CHAT_ID,
            f"⚠️ Пост #{post_id} не удалось опубликовать по расписанию, он снова ждёт решения (/queue)."
        )
        post, _ = await get_post(post_id)
        await notify_user(bot, post.user_id, POSTPONED_TEXT.format(post_id=post_id))

    for post_id in due:
        async with _slot_lock:
            async with async_session_maker() as session:
                await session.execute(
                    update(Post).where(Post.id == post_id, Post.status == "scheduled").values(scheduled_at=None)
                )
                await session.commit()
            slot = await next_slot()
            moved = await transition(post_id, ("scheduled",), "scheduled", scheduled_at=slot)
        if moved:
            post, _ = await get_post(post_id)
            await refresh_card(bot, post_id)
            await notify_user(
                bot, post.user_id,
                f"🕓 Время публикации поста #{post_id} изменилось: он выйдет {format_local(slot, with_zone=True)}."
            )


async def recover_interrupted(bot: Bot) -> None:
    async with async_session_maker() as session:
        stuck = list(await session.scalars(select(Post.id).where(Post.status == "publishing")))
    for post_id in stuck:
        await transition(post_id, ("publishing",), "pending", scheduled_at=None)
        await refresh_card(bot, post_id)
        await notify_user(
            bot, config.MODERATION_CHAT_ID,
            f"⚠️ Публикация поста #{post_id} прервалась из-за рестарта. "
            f"Проверь, нет ли его уже в канале, прежде чем одобрять снова."
        )


async def run_scheduler(bot: Bot) -> None:
    await recover_interrupted(bot)
    while True:
        try:
            await publish_due(bot)
        except Exception:
            logger.exception("Ошибка планировщика публикаций")
        await asyncio.sleep(CHECK_INTERVAL)
