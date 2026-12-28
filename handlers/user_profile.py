import math
import os

from aiogram import Bot, Router, types, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart, CommandObject
from aiogram.fsm.context import FSMContext
import psutil
from sqlalchemy import func, select, update

from config import config
from database.core import async_session_maker
from database.models import Post, User
from aiogram import html
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from states import UserState
from utils.access import is_admin
from utils.profile import HIDDEN_NOTICE, can_view_profile, profile_view
from utils.menu import edit_menu
from utils.text import RESERVED_NAME, clean_name, is_visible, parse_user_id
from datetime import datetime
from keyboards.inline import MyPostCallback, get_github_kb, get_post_link
from keyboards.reply import HIDE_PROFILE, SHOW_PROFILE, get_edit_profile_kb, get_main_reply_keyboard, get_back_to_menu_kb
from config import version
import time

router = Router()
BOT_START_TIME = datetime.now()
POSTS_PER_PAGE = 5
FOREIGN_MENU = "Это меню открыл другой человек. Отправь команду сам, чтобы получить своё."
STATUS_ICONS = {"pending": "⏳", "scheduled": "🕓", "approved": "🟢", "rejected": "🔴", "withdrawn": "↩️"}
psutil.cpu_percent(interval=None)
_proc = psutil.Process(os.getpid())
_proc.cpu_percent(interval=None)

def is_foreign_menu(query: CallbackQuery) -> bool:
    if query.message.chat.type == "private":
        return False
    request = getattr(query.message, "reply_to_message", None)
    return bool(request and request.from_user and request.from_user.id != query.from_user.id)


@router.message(F.chat.type == "private", CommandStart())
async def cmd_start(message: types.Message, command: CommandObject, is_new_user: bool = False):
    async with async_session_maker() as session:
        keyboard = get_main_reply_keyboard()

        target_user = None
        args = command.args or ""
        is_profile_link = args.startswith(("info_", "post_"))
        target_id = parse_user_id(args[5:]) if is_profile_link else None

        if target_id and args.startswith("post_"):
            post = await session.get(Post, target_id)
            if post and (post.status == "approved" or post.user_id == message.from_user.id):
                target_user = await session.get(User, post.user_id)
        elif target_id:
            target_user = await session.get(User, target_id)

        if is_profile_link and not is_new_user:
            if not target_user:
                await message.answer("<i>❌ Пользователь не найден.</i>")
                return
            text, kb = await profile_view(target_user, message.from_user.id, message.chat)
            await message.answer(text, reply_markup=kb)
            return

        if is_new_user:
            await message.answer(
                "👋 <b>Привет!</b>\n\n"
                "<i>Я — бот для предложки. Хочешь, чтобы твои фото попали в канал?</i> 📸\n\n"
                "👇 <b>Всё просто:</b> <i>отправь мне фото или видео прямо в этот чат, и мы начнём!</i>",
                reply_markup=keyboard
            )
            if target_user:
                text, kb = await profile_view(target_user, message.from_user.id, message.chat)
                await message.answer(text, reply_markup=kb)
        else:
            await message.answer(
                "✌️ <b>С возвращением!</b>\n\n"
                "<i>Есть новый контент? Кидай его в этот чат. 🚀</i>",
                reply_markup=keyboard
            )


@router.callback_query(F.data.regexp(r"^user_posts_\d{1,16}(_\d{1,6})?$"))
async def cb_user_posts(query: CallbackQuery):
    if is_foreign_menu(query):
        await query.answer(FOREIGN_MENU, show_alert=True)
        return

    parts = query.data.split("_")
    user_id = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else 1

    text, kb, error = await get_user_posts_payload(user_id, query.from_user.id, query.message.chat, page)
    if error:
        await query.answer(error, show_alert=True)
        return

    try:
        await edit_menu(query, text, kb)
    except TelegramBadRequest:
        pass

    await query.answer()

@router.message(Command("posts"))
@router.message(F.chat.type == "private", F.text == "📋 Мои посты")
async def cmd_posts(message: types.Message, command: CommandObject = None):
    target_user_id = message.from_user.id

    if command and command.args:
        target_user_id = parse_user_id(command.args)
        if target_user_id is None:
            return await message.answer("<i>❌ ID должен быть числом.</i>")

    text, kb, error = await get_user_posts_payload(target_user_id, message.from_user.id, message.chat)
    if error:
        return await message.answer(f"<i>{error}</i>")

    if message.chat.type == "private":
        await message.answer(text, reply_markup=kb)
    else:
        await message.reply(text, reply_markup=kb)


async def get_user_posts_payload(user_id: int, viewer_id: int, chat: types.Chat, page: int = 1):
    async with async_session_maker() as session:
        user = await session.get(User, user_id)
        if not user:
            return None, None, "Пользователь не найден"
        if not await can_view_profile(user, viewer_id, chat):
            return None, None, HIDDEN_NOTICE

        is_own = user_id == viewer_id and chat.type == "private"
        condition = [Post.user_id == user_id]
        condition.append(Post.status != "draft" if is_own else Post.status == "approved")

        total_posts = await session.scalar(select(func.count(Post.id)).where(*condition))
        total_pages = math.ceil(total_posts / POSTS_PER_PAGE)
        page = max(1, min(page, total_pages))
        posts = list(await session.scalars(
            select(Post)
            .where(*condition)
            .order_by(Post.created_at.desc(), Post.id.desc())
            .offset((page - 1) * POSTS_PER_PAGE)
            .limit(POSTS_PER_PAGE)
        ))

    if not posts:
        return None, None, "😑 Ты ещё ничего не присылал." if is_own else "😑 Опубликованных постов пока нет."

    buttons = []
    for post in posts:
        btn_text = f"#{post.id} · {post.created_at.strftime('%d.%m.%Y')}"
        if is_own:
            btn_text = f"{STATUS_ICONS.get(post.status, '⏳')} | {btn_text}"
        link = get_post_link(post.channel_message_id)
        if chat.type == "private" or chat.id == config.MODERATION_CHAT_ID:
            button = InlineKeyboardButton(text=btn_text, callback_data=MyPostCallback(action="view", post_id=post.id).pack())
        elif link:
            button = InlineKeyboardButton(text=btn_text, url=link)
        else:
            button = InlineKeyboardButton(text=f"{btn_text} · (нет ссылки)", callback_data="ignore")
        buttons.append([button])

    if total_pages > 1:
        nav_buttons = []
        if page > 1:
            nav_buttons.append(InlineKeyboardButton(text="⬅️ Назад", callback_data=f"user_posts_{user_id}_{page - 1}"))
        else:
            nav_buttons.append(InlineKeyboardButton(text="⛔️", callback_data="ignore"))

        nav_buttons.append(InlineKeyboardButton(text=f"• {page}/{total_pages} •", callback_data="ignore"))

        if page < total_pages:
            nav_buttons.append(InlineKeyboardButton(text="Вперед ➡️", callback_data=f"user_posts_{user_id}_{page + 1}"))
        else:
            nav_buttons.append(InlineKeyboardButton(text="⛔️", callback_data="ignore"))

        buttons.append(nav_buttons)

    buttons.append([
        InlineKeyboardButton(text="👤 К профилю", callback_data=f"user_info_{user_id}")
    ])

    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    if is_own:
        text = (
            f"📋 <b>Твои посты</b> <i>(Стр. {page}/{total_pages})</i>:\n"
            f"<i>👀 Нажми на пост, чтобы посмотреть его.</i>\n\n"
            f"<i>⏳ на проверке · 🕓 в очереди · 🟢 опубликован · 🔴 отклонён · ↩️ отозван</i>"
        )
    else:
        text = f"📋 <b>Посты пользователя {html.quote(user.full_name)}</b> <i>(Стр. {page}/{total_pages})</i>:"

    return text, kb, None

@router.callback_query(F.data == "ignore")
async def cb_ignore(query: CallbackQuery):
    await query.answer()

@router.callback_query(F.data.regexp(r"^user_info_\d{1,16}$"))
async def cb_user_info(query: CallbackQuery):
    if is_foreign_menu(query):
        await query.answer(FOREIGN_MENU, show_alert=True)
        return

    target_user_id = int(query.data.replace("user_info_", ""))

    async with async_session_maker() as session:
        target_user = await session.get(User, target_user_id)
        if not target_user:
            await query.answer("Пользователь не найден", show_alert=True)
            return

        text, kb = await profile_view(target_user, query.from_user.id, query.message.chat)

    try:
        await edit_menu(query, text, kb)
    except TelegramBadRequest:
        pass
    await query.answer()

@router.message(F.chat.type == "private", F.text.in_({"❌ Вернуться в меню", "⬅️ Назад"}))
async def back_to_menu(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("<i>😌 Вы вернулись в меню.</i>", reply_markup=get_main_reply_keyboard())

@router.message(Command("status"))
async def info(message: types.Message, bot: Bot):
    api_ms = await measure_api_ping(bot)

    text = (
            f"<b>ℹ️ Версия: {version}</b>\n"
            f"<b>🚀 Аптайм: {get_uptime_str()}</b>\n"
            f"<b>{get_usage_str(api_ms)}</b>\n\n"
            f"<i>👇🏻 Ознакомиться с исходным кодом можно по ссылке ниже.</i>"
        )
    await message.answer(text, reply_markup=get_github_kb())


@router.message(Command("profile"))
@router.message(F.chat.type == "private", F.text == "👤 Профиль")
async def cmd_profile(message: types.Message, command: CommandObject = None):
    target_id = message.from_user.id
    if command and command.args:
        target_id = parse_user_id(command.args)
        if target_id is None:
            return await message.answer("<i>❌ ID должен быть числом.</i>")

    async with async_session_maker() as session:
        user = await session.get(User, target_id)

        if not user:
             return await message.answer("<i>❌ Пользователь не найден.</i>")

    if user.user_id != message.from_user.id or message.chat.type != "private":
        text, kb = await profile_view(user, message.from_user.id, message.chat)
        if message.chat.type == "private":
            return await message.answer(text, reply_markup=kb)
        return await message.reply(text, reply_markup=kb)

    admin_status = "\n<b><i>👮🏻 Пользователь является администратором сообщества.</i></b>" if user.is_admin else ""
    visible = "твоё имя и что ты админ" if user.is_admin else "твоё имя"
    hidden_status = f"\n<b><i>🙈 Профиль скрыт: другие видят только {visible}.</i></b>" if user.is_hidden else ""
    text = (
        f"👤 <b>ТВОЙ ПРОФИЛЬ</b>\n"
        f"➖➖➖➖➖➖➖➖\n"
        f"🆔 <b>ID</b>: {user.user_id}\n"
        f"🏷 <b>Имя:</b> {html.quote(user.full_name)}\n"
        f"📝 <b>О себе:</b> {html.quote(user.description or 'Не заполнено')}\n"
        f"➖➖➖➖➖➖➖➖\n"
        f"📅 <b>Регистрация:</b> {user.created_at.strftime('%d.%m.%Y')}"
        f"{admin_status}{hidden_status}\n\n\n"
        f"👇 <i>Воспользуйся кнопками ниже, если хочешь изменить профиль.</i>"
    )
    await message.answer(text, reply_markup=get_edit_profile_kb(user.is_hidden))


@router.message(F.chat.type == "private", F.text.in_({HIDE_PROFILE, SHOW_PROFILE}))
async def toggle_hidden(message: types.Message):
    hide = message.text == HIDE_PROFILE
    async with async_session_maker() as session:
        await session.execute(update(User).where(User.user_id == message.from_user.id).values(is_hidden=hide))
        await session.commit()

    if hide:
        visible = "твоё имя и что ты админ" if await is_admin(message.from_user.id) else "твоё имя"
        text = (
            "<b>🙈 Профиль скрыт.</b>\n\n"
            f"<i>По ссылке из канала теперь видно только {visible}. "
            "Под постами имя остаётся, при желании его можно изменить.</i>"
        )
    else:
        text = "<b>👁 Профиль снова виден всем.</b>"
    await message.answer(text, reply_markup=get_edit_profile_kb(hide))

@router.message(F.chat.type == "private", F.text == "👤 Изменить имя")
@router.message(F.chat.type == "private", Command("set_name"))
async def start_new_name(message: types.Message, state: FSMContext):
    await message.answer(
        "<b>👤 Введи новое имя.</b>\n\n"
        "<i>Оно будет отображаться при публикации твоих постов.</i>", reply_markup=get_back_to_menu_kb()
    )
    await state.set_state(UserState.set_username)

@router.message(F.chat.type == "private", F.text == "✏️ Изменить описание")
@router.message(F.chat.type == "private", Command("set_desc"))
async def start_set_desc(message: types.Message, state: FSMContext):
    await message.answer(
    "✏️ <b>Напиши пару слов о себе.</b>\n\n"
    "<i>Это может быть твоё устройство, опыт съемки или город.</i>\n"
    "<i>Пример: iPhone 15 Pro, снимаю стрит-фото, Киев.</i>", reply_markup=get_back_to_menu_kb())
    await state.set_state(UserState.set_description)

@router.message(UserState.set_username)
async def process_username(message: types.Message, state: FSMContext):
    if not message.text:
        await message.answer("❌ Пришлите текст.")
        return

    new_username = clean_name(message.text)

    if not is_visible(new_username):
        await message.answer("❌ Имя не может быть пустым или невидимым.")
        return

    if RESERVED_NAME.search(new_username) and not await is_admin(message.from_user.id):
        await message.answer("❌ Это имя похоже на служебное. Выбери другое.")
        return

    if len(new_username) > 20:
        await message.answer("😭 Вы ввели слишком длинное имя!\n<i>Максимальное кол-во символов: 20</i>")
        return

    async with async_session_maker() as session:
        stmt = update(User).where(User.user_id == message.from_user.id).values(full_name=new_username)
        await session.execute(stmt)
        await session.commit()

    await message.answer(
        f"<b>✅ Имя обновлено!</b>\n\n<i>Теперь оно:</i>\n{html.quote(new_username)}",
        reply_markup=get_edit_profile_kb(await is_profile_hidden(message.from_user.id))
    )
    await state.clear()

@router.message(UserState.set_description)
async def process_description(message: types.Message, state: FSMContext):
    if not message.text:
        await message.answer("<i>❌ Пришлите текст.</i>")
        return

    new_desc = message.text

    if len(new_desc) > 200:
        await message.answer("😭 Вы ввели слишком длинное описание!\n<i>Максимальное кол-во символов: 200</i>")
        return

    async with async_session_maker() as session:
        stmt = update(User).where(User.user_id == message.from_user.id).values(description=new_desc)
        await session.execute(stmt)
        await session.commit()

    await message.answer(
        f"<b>✅ Описание обновлено!</b>\n\n<i>Теперь оно:</i>\n{html.quote(new_desc)}",
        reply_markup=get_edit_profile_kb(await is_profile_hidden(message.from_user.id))
    )
    await state.clear()

async def is_profile_hidden(user_id: int) -> bool:
    async with async_session_maker() as session:
        user = await session.get(User, user_id)
        return bool(user and user.is_hidden)

def get_uptime_str():
    now = datetime.now()
    delta = now - BOT_START_TIME

    days = delta.days
    seconds = delta.seconds

    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    return f"{days}д {hours}ч {minutes}м {secs}с"

def get_usage_str(api_ms: float) -> str:
    cpu = psutil.cpu_percent(interval=None)
    ram = psutil.virtual_memory()
    disk = psutil.disk_usage("/")
    bot_ram = _proc.memory_info().rss / 1024 ** 2
    bot_cpu = _proc.cpu_percent(interval=None)

    return (
        f"<b>📡 Пинг API:</b> {api_ms:.0f} мс\n"
        f"<b>🖥 CPU:</b> {cpu:.1f}%\n"
        f"<b>🧠 RAM:</b> {ram.used / 1024**3:.2f} / {ram.total / 1024**3:.2f} ГБ ({ram.percent:.0f}%)\n"
        f"<b>💾 Диск:</b> {disk.used / 1024**3:.1f} / {disk.total / 1024**3:.1f} ГБ ({disk.percent:.0f}%)\n"
        f"<b>🤖 Бот:</b> {bot_ram:.0f} МБ RAM, {bot_cpu:.1f}% CPU"
    )

async def measure_api_ping(bot) -> float:
    start = time.perf_counter()
    await bot.get_me()
    return (time.perf_counter() - start) * 1000
