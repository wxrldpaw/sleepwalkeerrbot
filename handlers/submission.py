import logging
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from aiohttp import ClientError
from aiogram import Router, types, F
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from sqlalchemy import func, select, update

from database.core import async_session_maker
from database.models import Post, User
from keyboards.reply import get_skip_cancel_kb, get_confirm_kb, get_main_reply_keyboard
from states import UserState
from utils.access import is_admin
from utils.admin_utils import send_post_to_moderation
from utils.channel_utils import build_channel_caption, send_media_messages
from utils.drafts import discard_draft
from utils.media import TRANSFER_TIMEOUT, convert_document, extract_media, is_too_big, visual_kind
from utils.post_service import get_post, transition
from utils.progress import ProgressMessage
from utils.text import MAX_POST_CAPTION, tg_len

logger = logging.getLogger(__name__)

router = Router()
router.message.filter(F.chat.type == "private")

MAX_POSTS_PER_HOUR = 15


async def posts_last_hour(user_id: int) -> int:
    async with async_session_maker() as session:
        return await session.scalar(
            select(func.count(Post.id)).where(
                Post.user_id == user_id,
                Post.status != "draft",
                Post.created_at > datetime.utcnow() - timedelta(hours=1)
            )
        )


async def convert_files(message: types.Message, media: list[dict], folder: Path) -> tuple[list[dict], str | None]:
    documents = [item for item in media if item["type"] == "document"]
    if not documents:
        return media, None
    if len(documents) < len(media) or not all(visual_kind(item) for item in documents):
        return media, None
    if any(is_too_big(item) for item in documents):
        return media, "Файл больше 20 МБ, такой бот не может обработать"

    converted = []
    async with ProgressMessage(message.bot, message.chat.id, "🛠 Подготовлено файлов", len(documents)) as progress:
        for index, item in enumerate(documents):
            await progress.update(index)
            try:
                converted.append(await convert_document(message.bot, item, folder, index))
            except Exception as e:
                logger.warning("Файл не преобразован: %s", type(e).__name__)
                return media, "Не получилось преобразовать файл"
    return converted, None


async def send_preview(message: types.Message, post: Post, author: User, media: list[dict]) -> list[dict]:
    sent = await send_media_messages(
        message.bot, message.chat.id, media, build_channel_caption(post, author), request_timeout=TRANSFER_TIMEOUT
    )
    result = []
    for original, item, sent_message in zip(post.media_content, media, sent):
        fresh = extract_media(sent_message) if "upload" in item else None
        if fresh:
            fresh["file_unique_id"] = original["file_unique_id"]
            fresh["spoiler"] = original["spoiler"]
        result.append(fresh or original)
    return result


async def show_preview(message: types.Message, state: FSMContext, post_id: int) -> None:
    post, author = await get_post(post_id)
    if not post or not author or post.user_id != message.from_user.id:
        await message.answer("<i>Ошибка. Пост не найден.</i>", reply_markup=get_main_reply_keyboard())
        await state.clear()
        return

    await state.set_state(UserState.preparing)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        media, problem = await convert_files(message, post.media_content, Path(folder))
        if (await state.get_data()).get("current_post_id") != post_id:
            return

        await message.answer("<b>👀 Так пост будет выглядеть в канале:</b>")
        try:
            try:
                media = await send_preview(message, post, author, media)
            except (TelegramAPIError, ClientError, TimeoutError) as e:
                if media is post.media_content:
                    raise
                logger.warning("Преобразованные файлы не отправлены: %s", type(e).__name__)
                problem = "Не получилось преобразовать файл"
                media = await send_preview(message, post, author, post.media_content)
        except (TelegramAPIError, ClientError, TimeoutError):
            if (await state.get_data()).get("current_post_id") == post_id:
                await discard_draft(state)
                await state.clear()
            await message.answer(
                "<b>❌ Telegram не принял этот пост.</b>\n<i>Попробуй отправить файлы ещё раз.</i>",
                reply_markup=get_main_reply_keyboard()
            )
            return

    if (await state.get_data()).get("current_post_id") != post_id:
        return
    if media != post.media_content:
        async with async_session_maker() as session:
            await session.execute(update(Post).where(Post.id == post_id).values(media_content=media))
            await session.commit()

    if problem:
        await message.answer(
            f"<b>📎 {problem}, поэтому пост выйдет файлом.</b>\n"
            f"<i>Чтобы в канале было обычное фото или видео, нажми «❌ Отмена» и пришли его не как файл.</i>"
        )
    await message.answer("🚀 <b>Всё верно? Отправляем?</b>", reply_markup=get_confirm_kb())
    await state.set_state(UserState.confirm_sending)


@router.message(F.photo | F.video | F.animation | F.document)
async def handle_media_submission(message: types.Message, state: FSMContext, album: list[types.Message] = None):
    await discard_draft(state)
    await state.clear()

    if await posts_last_hour(message.from_user.id) >= MAX_POSTS_PER_HOUR and not await is_admin(message.from_user.id):
        await message.answer(
            "<b>🐢 Слишком много постов за час.</b>\n<i>Модераторы не успевают, попробуй чуть позже.</i>",
            reply_markup=get_main_reply_keyboard()
        )
        return

    if not album:
        album = [message]

    if len(album) > 10:
        await message.answer("⚠️ Максимум 10 файлов. Лишние обрезаны.")
        album = album[:10]

    media_content = [media for msg in album if (media := extract_media(msg))]
    captioned = next((msg for msg in album if msg.caption), None)
    too_long = captioned is not None and tg_len(captioned.caption) > MAX_POST_CAPTION
    if too_long:
        captioned = None

    async with async_session_maker() as session:
        new_post = Post(
            user_id=message.from_user.id,
            media_group_id=message.media_group_id,
            caption=captioned.caption if captioned else None,
            caption_html=captioned.html_text if captioned else None,
            media_content=media_content,
            status="draft"
        )
        session.add(new_post)
        await session.commit()
        post_id = new_post.id

    await state.update_data(current_post_id=post_id)

    if captioned:
        await show_preview(message, state, post_id)
        return

    if too_long:
        intro = f"<b>📥 Файлы приняты, но описание длиннее {MAX_POST_CAPTION} символов.</b>"
    else:
        intro = f"<b>📥 Принято файлов: {len(media_content)}, без описания.</b>"
    await message.answer(
        f"{intro}\n<i>👇🏻 Напиши описание к посту, или нажми кнопку:</i>",
        reply_markup=get_skip_cancel_kb()
    )
    await state.set_state(UserState.submit_content)


@router.message(F.text == "❌ Отмена", UserState.submit_content)
@router.message(F.text == "❌ Отмена", UserState.confirm_sending)
async def cancel_submission(message: types.Message, state: FSMContext):
    post_id = (await state.get_data()).get("current_post_id") or 0
    is_deleted = await discard_draft(state)
    await state.clear()

    post, _ = await get_post(post_id)
    if not is_deleted and post and post.user_id == message.from_user.id:
        await message.answer(
            "<b>📤 Пост уже отправлен модераторам.</b>\n<i>Отозвать его можно в «👤 Профиль» → «📋 Мои посты».</i>",
            reply_markup=get_main_reply_keyboard()
        )
        return
    await message.answer("<i>❌ Создание поста отменено.</i>", reply_markup=get_main_reply_keyboard())


@router.message(F.text == "➡️ Пропустить", UserState.submit_content)
async def skip_description(message: types.Message, state: FSMContext):
    data = await state.get_data()
    await show_preview(message, state, data.get("current_post_id") or 0)


@router.message(UserState.submit_content, F.text)
async def process_post_description(message: types.Message, state: FSMContext):
    length = tg_len(message.text)
    if length > MAX_POST_CAPTION:
        await message.answer(
            f"<b>❌ Слишком длинное описание: {length} из {MAX_POST_CAPTION} символов.</b>\n"
            f"<i>Пришли вариант короче.</i>"
        )
        return

    post_id = (await state.get_data()).get("current_post_id") or 0
    async with async_session_maker() as session:
        post = await session.get(Post, post_id)
        if post and post.user_id == message.from_user.id and post.status == "draft":
            post.caption = message.text
            post.caption_html = message.html_text
            await session.commit()

    await show_preview(message, state, post_id)


@router.message(UserState.submit_content)
async def wrong_description(message: types.Message):
    await message.answer("<i>✍️ Пришли описание текстом или нажми «➡️ Пропустить».</i>")


@router.message(UserState.confirm_sending, F.text == "🚀 Отправить")
async def confirm_and_send(message: types.Message, state: FSMContext):
    post_id = (await state.get_data()).get("current_post_id") or 0

    post, _ = await get_post(post_id)
    is_own = post is not None and post.user_id == message.from_user.id
    if not is_own or not await transition(post_id, ("draft",), "pending"):
        if not is_own:
            await message.answer("<i>Ошибка. Пост не найден.</i>", reply_markup=get_main_reply_keyboard())
            await state.clear()
        return

    files = len(post.media_content)
    async with ProgressMessage(message.bot, message.chat.id, "📤 Отправлено медиа", files) as progress:
        delivered = await send_post_to_moderation(message.bot, post_id, progress.update)

    current_post_id = (await state.get_data()).get("current_post_id")
    if not delivered and current_post_id != post_id:
        await message.answer(
            f"<b>⚠️ Пост #{post_id} сохранён, но модераторам пока не дошёл.</b>\n<i>Они увидят его в своей очереди.</i>"
        )
        return

    if not delivered:
        await transition(post_id, ("pending",), "draft")
        await message.answer(
            "<b>❌ Не получилось передать пост модераторам.</b>\n"
            "<i>Он сохранён, нажми «🚀 Отправить» ещё раз чуть позже.</i>",
            reply_markup=get_confirm_kb()
        )
        return

    has_new_draft = current_post_id not in (None, post_id)
    if not has_new_draft:
        await state.clear()
    await message.answer(
        f"✅ <b>Пост #{post_id} успешно отправлен!</b>\n📎 Медиа отправлено: {files}/{files}\n<i>Спасибо, что присылаете контент! 😌</i>",
        reply_markup=None if has_new_draft else get_main_reply_keyboard()
    )


@router.message(UserState.confirm_sending)
async def wrong_confirmation(message: types.Message):
    await message.answer("<i>👇🏻 Нажми «🚀 Отправить» или «❌ Отмена».</i>", reply_markup=get_confirm_kb())


@router.message(UserState.preparing)
async def still_preparing(message: types.Message):
    await message.answer("<i>🛠 Ещё готовлю файлы. Чтобы прервать, нажми /start.</i>")
