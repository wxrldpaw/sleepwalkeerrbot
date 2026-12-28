import re
from dataclasses import dataclass
from datetime import datetime

from aiogram import F, Router, html
from aiogram.filters import Command, CommandObject
from aiogram.types import BufferedInputFile, Message
from sqlalchemy import func, or_, select

from config import config
from database.core import async_session_maker
from database.models import BanLog, ModLog, Post, User
from utils.period import Period, parse_period
from utils.text import cut, parse_user_id, tg_len
from utils.timefmt import format_local

router = Router()
router.message.filter(F.chat.id == config.MODERATION_CHAT_ID)

DEFAULT_PERIOD = "7d"
MAX_MESSAGE = 3500
USAGE = (
    "<b>⚠️ Использование:</b> <code>/history [ID] [время]</code>\n\n"
    "<b>ID</b> — админа (покажу, что он делал) или юзера (что делали с ним).\n"
    "<b>Время</b> — <code>12h</code>, <code>7d</code>, <code>2w</code>, "
    "<code>01.12.2026</code>, <code>01.12-15.12</code> или <code>all</code> за всё время.\n\n"
    "Без времени — за последние 7 дней."
)
ACTION_NAMES = {
    "approve": "🟢 публикация",
    "reject": "🔴 отказ",
    "edit": "✏️ правка текста",
    "schedule": "🕓 в очередь",
    "unqueue": "↩️ из очереди",
    "ban": "🔨 бан",
    "unban": "✅ разбан",
}


@dataclass
class Event:
    moment: datetime
    action: str
    admin_id: int | None
    admin_name: str | None
    user_id: int | None
    post_id: int | None
    details: str | None


def parse_args(args: str | None) -> tuple[int | None, Period] | None:
    user_id, period = None, None
    for token in re.sub(r"\s*[-–—]\s*", "-", args or "").split():
        if token.isdigit() and user_id is None:
            user_id = parse_user_id(token)
            if user_id is None:
                return None
        elif period is None:
            period = parse_period(token)
            if period is None:
                return None
        else:
            return None
    return user_id, period or parse_period(DEFAULT_PERIOD)


async def load_events(period: Period, admin_id: int | None, user_id: int | None) -> list[Event]:
    actions, bans = select(ModLog), select(BanLog)
    if admin_id is not None:
        actions = actions.where(ModLog.admin_id == admin_id)
        bans = bans.where(BanLog.banned_by_admin_id == admin_id)
    if user_id is not None:
        actions = actions.where(ModLog.user_id == user_id)
        bans = bans.where(BanLog.user_id == user_id)
    if period.start:
        actions = actions.where(ModLog.created_at >= period.start)
        bans = bans.where(BanLog.ban_time >= period.start)
    if period.end:
        actions = actions.where(ModLog.created_at < period.end)
        bans = bans.where(BanLog.ban_time < period.end)

    async with async_session_maker() as session:
        events = [
            Event(row.created_at, row.action, row.admin_id, row.admin_name, row.user_id, row.post_id, row.details)
            for row in await session.scalars(actions)
        ] + [
            Event(
                row.ban_time, "ban", row.banned_by_admin_id, row.banned_by_admin_name, row.user_id, None,
                " · ".join(filter(None, [
                    row.reason, f"до {format_local(row.banned_until)}" if row.banned_until else "навсегда"
                ]))
            )
            for row in await session.scalars(bans)
        ]
    return sorted(events, key=lambda event: event.moment, reverse=True)


async def find_subject(user_id: int) -> tuple[bool, str | None]:
    async with async_session_maker() as session:
        user = await session.get(User, user_id)
        name = user.full_name if user else None
        is_moderator = bool(user and user.is_admin)
        if not is_moderator:
            is_moderator = await session.scalar(select(or_(
                select(ModLog.id).where(ModLog.admin_id == user_id).exists(),
                select(BanLog.id).where(BanLog.banned_by_admin_id == user_id).exists()
            )))
    return bool(is_moderator), name


async def user_summary(user_id: int) -> str:
    async with async_session_maker() as session:
        user = await session.get(User, user_id)
        counts = dict((await session.execute(
            select(Post.status, func.count()).where(Post.user_id == user_id).group_by(Post.status)
        )).all())
    banned = user.banned_reason is not None and (user.banned_until is None or user.banned_until > datetime.utcnow())
    return (
        f"Опубликовано: {counts.get('approved', 0)}, отклонено: {counts.get('rejected', 0)}, "
        f"ждут: {counts.get('pending', 0) + counts.get('scheduled', 0)}\n"
        f"Сейчас забанен: {'да' if banned else 'нет'}"
    )


def render_event(event: Event, show_admin: bool, show_user: bool, detail_limit: int | None) -> tuple[str, str]:
    parts = [format_local(event.moment), ACTION_NAMES.get(event.action, event.action)]
    if event.post_id:
        parts[-1] += f" #post_{event.post_id}"
    if show_user and event.user_id:
        parts.append(f"юзер {event.user_id}")
    if show_admin:
        name = event.admin_name or "по расписанию"
        if detail_limit:
            name = cut(name, 40)
        elif event.admin_id:
            name = f"{name} ({event.admin_id})"
        parts.append(name)

    details = " ".join((event.details or "").split())
    return " · ".join(parts), cut(details, detail_limit) if detail_limit else details


@router.message(Command("history"))
async def cmd_history(message: Message, command: CommandObject):
    parsed = parse_args(command.args)
    if parsed is None:
        await message.answer(USAGE)
        return
    subject_id, period = parsed

    title, summary = "Действия модераторов", ""
    is_moderator = False
    if subject_id is not None:
        is_moderator, name = await find_subject(subject_id)
        if name is None and not is_moderator:
            await message.answer("<b>❌ Пользователь с таким ID не найден в базе.</b>")
            return
        title = f"{'Действия админа' if is_moderator else 'История юзера'} {name or 'без имени'} ({subject_id})"
        if not is_moderator:
            summary = await user_summary(subject_id) + "\n"

    events = await load_events(
        period,
        admin_id=subject_id if is_moderator else None,
        user_id=subject_id if subject_id is not None and not is_moderator else None
    )
    show_admin, show_user = not is_moderator, subject_id is None or is_moderator
    header = f"<b>📜 {html.quote(title)}</b>\n<i>{period.title}, записей: {len(events)}</i>\n{summary}"

    if not events:
        await message.answer(header)
        return

    lines, length = [], tg_len(header)
    for event in events:
        line, details = render_event(event, show_admin, show_user, 80)
        length += tg_len(line) + tg_len(details) + 5
        if length > MAX_MESSAGE:
            break
        lines.append(html.quote(line) + (f"\n   <i>{html.quote(details)}</i>" if details else ""))
    else:
        await message.answer(f"{header}\n" + "\n".join(lines))
        return

    rows = [title, f"{period.title}, записей: {len(events)}", summary]
    for event in events:
        line, details = render_event(event, show_admin, show_user, None)
        rows.append(line + (f"\n   {details}" if details else ""))
    file = BufferedInputFile(
        "\n".join(rows).encode("utf-8-sig"), filename=f"history_{subject_id or 'all'}_{datetime.now():%Y-%m-%d}.txt"
    )
    await message.answer_document(file, caption=header)
