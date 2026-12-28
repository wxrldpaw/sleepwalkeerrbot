from datetime import datetime

from aiogram import Bot, F, Router, html
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import func, select

from config import config
from database.core import async_session_maker
from database.models import BanLog, ModLog, Post, User
from handlers.moderation import CanModerate
from utils.admin_utils import send_post_to_moderation
from utils.text import cut, parse_user_id
from utils.timefmt import format_local

router = Router()
router.message.filter(F.chat.id == config.MODERATION_CHAT_ID)

RESEND_BATCH = 5
LIST_LIMIT = 15

ACTION_NAMES = {
    "approve": "🟢 публикация",
    "reject": "🔴 отказ",
    "edit": "✏️ правка текста",
    "schedule": "🕓 в очередь",
    "unqueue": "↩️ из очереди",
    "ban": "🔨 бан",
    "unban": "✅ разбан",
}


@router.message(Command("queue"))
async def cmd_queue(message: Message):
    async with async_session_maker() as session:
        total = await session.scalar(select(func.count(Post.id)).where(Post.status == "pending"))
        pending = list(await session.scalars(
            select(Post).where(Post.status == "pending").order_by(Post.id).limit(LIST_LIMIT)
        ))
        scheduled = list(await session.scalars(
            select(Post).where(Post.status == "scheduled").order_by(Post.scheduled_at).limit(LIST_LIMIT)
        ))

    lines = [f"<b>⏳ Ждут решения: {total}</b>"]
    lines += [f"#{post.id} · прислан {format_local(post.created_at)}" for post in pending]
    if total > len(pending):
        lines.append(f"…и ещё {total - len(pending)}")
    lines.append("\n<b>🕓 Запланированы:</b>" if scheduled else "\n<i>Запланированных постов нет.</i>")
    lines += [f"#{post.id} · выйдет {format_local(post.scheduled_at)}" for post in scheduled]

    await message.answer("\n".join(lines), reply_markup=resend_keyboard(0) if pending else None)


def resend_keyboard(after_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=f"📨 Прислать карточки (до {RESEND_BATCH})", callback_data=f"resend_{after_id}")
    ]])


@router.callback_query(F.data.regexp(r"^resend_\d{1,15}$"), CanModerate())
async def resend_cards(query: CallbackQuery, bot: Bot):
    after_id = int(query.data.removeprefix("resend_"))
    async with async_session_maker() as session:
        post_ids = list(await session.scalars(
            select(Post.id)
            .where(Post.status == "pending", Post.id > after_id)
            .order_by(Post.id)
            .limit(RESEND_BATCH + 1)
        ))

    await query.answer("Отправляю..." if post_ids else "Больше постов нет", show_alert=not post_ids)
    if not post_ids:
        return

    batch = post_ids[:RESEND_BATCH]
    failed = [post_id for post_id in batch if not await send_post_to_moderation(bot, post_id)]
    text = f"📨 Отправлено карточек: {len(batch) - len(failed)}."
    if failed:
        text += "\n⚠️ Не удалось: " + ", ".join(f"#{post_id}" for post_id in failed)
    has_more = len(post_ids) > RESEND_BATCH
    await bot.send_message(
        config.MODERATION_CHAT_ID, text,
        reply_markup=resend_keyboard(batch[-1]) if has_more else None
    )


@router.message(Command("history"))
async def cmd_history(message: Message, command: CommandObject):
    user_id = None
    if command.args:
        user_id = parse_user_id(command.args)
        if user_id is None:
            await message.answer("<b>⚠️ Использование:</b> <code>/history [ID]</code>")
            return

    actions = select(ModLog).order_by(ModLog.id.desc()).limit(LIST_LIMIT)
    bans = select(BanLog).order_by(BanLog.id.desc()).limit(LIST_LIMIT)
    header = "<b>📜 Последние действия модераторов</b>"

    async with async_session_maker() as session:
        if user_id is not None:
            user = await session.get(User, user_id)
            if not user:
                await message.answer("<b>❌ Пользователь с таким ID не найден в базе.</b>")
                return
            actions = actions.where(ModLog.user_id == user_id)
            bans = bans.where(BanLog.user_id == user_id)

            counts = dict((await session.execute(
                select(Post.status, func.count()).where(Post.user_id == user_id).group_by(Post.status)
            )).all())
            banned = user.banned_reason is not None and (
                user.banned_until is None or user.banned_until > datetime.utcnow()
            )
            header = (
                f"<b>📜 История: {html.quote(user.full_name)}</b> (<code>{user_id}</code>)\n"
                f"Опубликовано: {counts.get('approved', 0)}, отклонено: {counts.get('rejected', 0)}, "
                f"ждут: {counts.get('pending', 0) + counts.get('scheduled', 0)}\n"
                f"Сейчас забанен: {'да' if banned else 'нет'}"
            )

        events = [
            (row.created_at, row.action, row.admin_name, row.user_id, row.post_id, row.details)
            for row in await session.scalars(actions)
        ] + [
            (row.ban_time, "ban", row.banned_by_admin_name, row.user_id, None, row.reason)
            for row in await session.scalars(bans)
        ]

    events.sort(key=lambda event: event[0], reverse=True)
    lines = []
    for moment, action, admin_name, target_id, post_id, details in events[:LIST_LIMIT]:
        line = f"{format_local(moment)} · {ACTION_NAMES.get(action, action)}"
        if post_id:
            line += f" #{post_id}"
        if user_id is None and target_id:
            line += f" · <code>{target_id}</code>"
        line += f" · {html.quote(cut(admin_name or 'по расписанию', 40))}"
        if details:
            line += f"\n   <i>{html.quote(cut(details, 80))}</i>"
        lines.append(line)

    await message.answer(f"{header}\n\n" + ("\n".join(lines) or "<i>Записей пока нет.</i>"))
