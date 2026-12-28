import re

from aiogram import Router, F, Bot, types
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.filters import CommandObject, Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardRemove, FSInputFile
from aiogram.utils.chat_action import ChatActionSender
from sqlalchemy import select, update
from aiogram import html
from aiogram.exceptions import TelegramBadRequest

from config import config
from database.core import async_session_maker
from database.models import User, Post, BanLog
from keyboards.inline import AdminCallback, AdminToggleCallback, get_profile_kb
from datetime import datetime, timedelta
from aiogram.fsm.context import FSMContext
from aiogram.enums import ChatAction
from utils.channel_utils import send_post_to_channel
import sys
import asyncio
import io
import os
from keyboards.inline import get_reply_to_moder_kb
from utils.access import is_admin
from utils.backup import send_backup
from utils.menu import edit_menu
from utils.moderation import ban_user, log_action, notify_user, send_admin_reply
from utils.profile import profile_view
from utils.text import parse_user_id
from utils.user_export import send_user_export

router = Router()
owner_router = Router()
owner_router.message.filter(F.from_user.id == config.ADMIN_ID)

@router.callback_query(AdminToggleCallback.filter())
async def process_admin_toggle(query: CallbackQuery, callback_data: AdminToggleCallback):
    if query.from_user.id != config.ADMIN_ID:
        await query.answer("⛔ У вас нет прав для изменения статуса администраторов!", show_alert=True)
        return

    target_user_id = callback_data.user_id
    action = callback_data.action

    async with async_session_maker() as session:
        user = await session.get(User, target_user_id)
        if not user:
            await query.answer("Пользователь не найден в базе данных!", show_alert=True)
            return

        if action == "promote":
            user.is_admin = True
            alert_text = f"👑 Пользователь {user.full_name} назначен администратором!"
        elif action == "demote":
            if user.user_id == config.ADMIN_ID:
                await query.answer("С главного админа права снять нельзя.", show_alert=True)
                return
            user.is_admin = False
            alert_text = f"❌ Права администратора у {user.full_name} отозваны!"
        else:
            await query.answer("Неизвестное действие!")
            return

        await session.commit()

        await query.answer(alert_text, show_alert=True)

        public_text, new_kb = await profile_view(user, query.from_user.id, query.message.chat)

        try:
            await edit_menu(query, public_text, new_kb)
        except TelegramBadRequest:
            pass


async def can_manage(message: types.Message) -> bool:
    if message.from_user is None:
        return False
    if message.from_user.id == config.ADMIN_ID:
        return True
    return message.chat.id == config.MODERATION_CHAT_ID and await is_admin(message.from_user.id)


async def handle_reply(message: types.Message, command: CommandObject, bot: Bot, media: list[types.Message]):
    args = (command.args or "").split(maxsplit=1)
    if not args:
        await message.answer(
            "<b>⚠️ Использование:</b> <code>/reply ID ТЕКСТ СООБЩЕНИЯ</code>\n"
            "<i>Можно приложить фото, видео или файлы: команду пиши в подписи к ним.</i>"
        )
        return

    target_id = parse_user_id(args[0])
    if target_id is None:
        await message.answer("<b>❌ ID должен быть числом.</b>")
        return

    reply_text = args[1] if len(args) > 1 else ""
    if not reply_text and not media:
        await message.answer("<b>⚠️ Вы забыли написать текст сообщения.</b>")
        return

    await send_admin_reply(bot, message, target_id, reply_text, [item.message_id for item in media])


@owner_router.message(F.media_group_id)
@router.message(F.chat.id == config.MODERATION_CHAT_ID, F.media_group_id)
async def reply_with_album(message: types.Message, bot: Bot, album: list[types.Message]):
    for item in album:
        found = await Command("reply")(item, bot)
        if found:
            if not await can_manage(item):
                await item.answer("<b>⛔️ Ты не можешь использовать эту команду.</b>")
                return
            await handle_reply(item, found["command"], bot, album)
            return
    raise SkipHandler


@owner_router.message(Command("reply"))
@router.message(Command("reply"))
async def cmd_admin_reply(message: types.Message, command: CommandObject, bot: Bot):
    if not await can_manage(message):
        await message.answer("<b>⛔️ Ты не можешь использовать эту команду.</b>")
        return

    await handle_reply(message, command, bot, [] if message.text else [message])


@router.message(Command("ban"))
async def cmd_manual_ban(message: types.Message, command: CommandObject, bot: Bot):
    if not await can_manage(message):
        await message.answer("<b>⛔️ Ты не можешь использовать эту команду.</b>")
        return

    if not command.args:
        await message.answer(
            "⚠️ <b>Использование:</b>\n"
            "<code>/ban ID [время] [причина]</code>\n\n"
            "⏳ <b>Примеры времени:</b> <code>10m</code> (минуты), <code>2h</code> (часы), <code>5d</code> (дни), <code>3w</code> (недели).\n"
            "🔒 Без указания времени — бан навсегда."
        )
        return

    args = command.args.strip().split()

    target_id = parse_user_id(args[0])
    if target_id is None:
        await message.answer("<b>❌ ID должен быть числом.</b>")
        return

    banned_until_date = None
    time_str = "навсегда"
    reason_text = None
    reason_start_idx = 1

    if len(args) > 1:
        time_match = re.match(r"^(\d+)([mhdw])$", args[1].lower())
        if time_match:
            if len(time_match.group(1)) > 5:
                await message.answer("<b>❌ Слишком большой срок.</b> Для вечного бана не указывай время.")
                return

            amount = int(time_match.group(1))
            unit = time_match.group(2)

            now = datetime.utcnow()
            if unit == 'm':
                banned_until_date = now + timedelta(minutes=amount)
                time_str = f"на {amount} мин."
            elif unit == 'h':
                banned_until_date = now + timedelta(hours=amount)
                time_str = f"на {amount} ч."
            elif unit == 'd':
                banned_until_date = now + timedelta(days=amount)
                time_str = f"на {amount} дн."
            elif unit == 'w':
                banned_until_date = now + timedelta(weeks=amount)
                time_str = f"на {amount} нед."

            reason_start_idx = 2
        elif args[1].lower() in ['max', 'm', 'perm']:
            reason_start_idx = 2

    if len(args) > reason_start_idx:
        reason_text = " ".join(args[reason_start_idx:])

    error = await ban_user(bot, target_id, message.from_user, banned_until_date, reason_text)
    if error:
        await message.answer(f"<b>❌ {error}</b>")
        return

    async with async_session_maker() as session:
        user = await session.get(User, target_id)

    admin_reply = f"🔨 Пользователь <a href='tg://user?id={target_id}'>{html.quote(user.full_name)}</a> заблокирован <b>{time_str}</b>"
    if banned_until_date:
        admin_reply += f" (до {banned_until_date.strftime('%d.%m.%Y %H:%M')} UTC)"

    if reason_text:
        admin_reply += f"\n📝 Причина: <i>{html.quote(reason_text)}</i>"

    await message.answer(admin_reply)


@router.message(Command("unban"))
async def cmd_unban_user(message: types.Message, command: CommandObject, bot: Bot):
    if not await can_manage(message):
        await message.answer("<b>⛔️ Ты не можешь использовать эту команду.</b>")
        return

    if not command.args:
        await message.answer("<i>⚠️ Использование:</i> <code>/unban ID_ПОЛЬЗОВАТЕЛЯ</code>")
        return

    target_id = parse_user_id(command.args)
    if target_id is None:
        await message.answer("<b>❌ ID должен быть числом.</b>")
        return

    async with async_session_maker() as session:
        user = await session.get(User, target_id)

        if not user:
            await message.answer("<b>❌ Пользователь с таким ID не найден в базе.</b>")
            return

        if user.banned_reason is None:
            await message.answer("<b>ℹ️ Этот пользователь и так не забанен.</b>")
            return

        user.banned_until = None
        user.banned_reason = None
        await session.commit()

        await message.answer(
            f"✅ Пользователь <a href='tg://user?id={target_id}'>{html.quote(user.full_name)}</a> разбанен!"
        )

    await log_action("unban", message.from_user, target_id)
    await notify_user(bot, target_id, "✅ <b>Ваш аккаунт был разблокирован модератором.</b>")


@router.message(Command("sh", "shell"))
async def cmd_shell(message: types.Message, command: CommandObject):
    if message.from_user.id != config.ADMIN_ID:
        await message.answer("<b>⛔️ Ты не можешь использовать эту команду.</b>")
        return

    cmd = command.args
    if not cmd:
        await message.answer("Введите команду, например: <code>/sh ls -la</code>")
        return

    await message.answer(f"⏳ Выполняю: <code>{html.quote(cmd)}</code>...")

    process = await asyncio.create_subprocess_shell(
        cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )

    stdout, stderr = await process.communicate()

    output = stdout.decode().strip()
    error = stderr.decode().strip()

    text = ""
    if output:
        text += f"<b>Output:</b>\n<pre>{html.quote(output)}</pre>\n"
    if error:
        text += f"<b>Error:</b>\n<pre>{html.quote(error)}</pre>"

    if not text:
        text = "<i>(Команда выполнена без вывода)</i>"

    if len(text) > 4000:
        from aiogram.types import BufferedInputFile
        file = BufferedInputFile(text.encode(), filename="output.txt")
        await message.answer_document(file, caption="Вывод слишком длинный, вот файл.")
    else:
        await message.answer(text)

@router.message(Command("py", "python"))
async def cmd_exec_python(message: types.Message, command: CommandObject):
    if message.from_user.id != config.ADMIN_ID:
        await message.answer("<b>⛔️ Ты не можешь использовать эту команду.</b>")
        return

    code = command.args
    if not code:
        await message.answer("Напиши код, например: <code>/py print(2+2)</code>")
        return

    old_stdout = sys.stdout
    redirected_output = sys.stdout = io.StringIO()

    try:
        func_code = (
            "async def __ex():\n" +
            "\n".join(f"    {line}" for line in code.split("\n")) +
            "\n    return locals()"
        )

        local_vars = {
            "message": message,
            "bot": message.bot,
            "config": config,
            "os": os,
            "sys": sys,
        }

        exec(func_code, globals(), local_vars)
        await local_vars["__ex"]()

    except Exception as e:
        await message.answer(f"❌ <b>Ошибка:</b>\n<code>{html.quote(str(e))}</code>")
        return
    finally:
        sys.stdout = old_stdout

    output = redirected_output.getvalue()

    if output:
        if len(output) > 4000:
             await message.answer("Вывод слишком большой.")
        else:
             await message.answer(f"🐍 <b>Результат:</b>\n<pre>{html.quote(output)}</pre>")
    else:
        await message.answer("🐍 Код выполнен (вывода нет).")

@router.message(Command("clean_kb"))
async def clean_keyboard(message: types.Message):
    if message.chat.id != config.MODERATION_CHAT_ID:
        await message.answer("<b>⛔️ Ты не можешь использовать эту команду.</b>")
        return

    await message.answer(
        "<b>🖕🏻 Клавиатура удалена.</b>",
        reply_markup=ReplyKeyboardRemove()
    )


@router.message(Command("export_db"))
async def cmd_export_db(message: types.Message):
    if message.from_user.id != config.ADMIN_ID:
        await message.answer("<b>⛔️ Ты не можешь использовать эту команду.</b>")
        return

    try:
        await message.bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.UPLOAD_DOCUMENT)
        await send_backup(message.bot)
    except Exception as e:
        await message.answer(f"❌ Не удалось отправить бэкап:\n<code>{html.quote(str(e))}</code>")
        return

    if message.chat.id != config.ADMIN_ID:
        await message.answer("<b>📦 Бэкап отправлен главному админу в личку.</b>")


@router.message(Command("export_user"))
async def cmd_export_user(message: types.Message, command: CommandObject):
    if not await can_manage(message):
        await message.answer("<b>⛔️ Ты не можешь использовать эту команду.</b>")
        return

    target_id = message.from_user.id
    if command.args:
        target_id = parse_user_id(command.args)
        if target_id is None:
            await message.answer("<b>⚠️ Использование:</b> <code>/export_user [ID]</code>")
            return

    try:
        await message.bot.send_chat_action(chat_id=message.chat.id, action=ChatAction.UPLOAD_DOCUMENT)
        found = await send_user_export(message.bot, target_id, message.chat.id)
    except Exception as e:
        await message.answer(f"❌ Не удалось отправить данные:\n<code>{html.quote(str(e))}</code>")
        return

    if not found:
        await message.answer("<b>❌ Пользователь с таким ID не найден в базе.</b>")
