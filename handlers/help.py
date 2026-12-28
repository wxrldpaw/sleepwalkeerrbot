import logging

from aiogram import F, types, Router, Bot, html
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from keyboards.reply import get_help_kb, get_main_reply_keyboard, get_back_kb
from states import UserState
from config import config
from typing import Union
from utils.drafts import discard_draft
from utils.limits import RateLimiter
from utils.text import tg_len


logger = logging.getLogger(__name__)

router = Router()
router.message.filter(F.chat.type == "private")

MAX_SUPPORT_TEXT = 3500
support_limiter = RateLimiter(limit=8, period=600)

@router.message(F.text == "✝️ Нужна помощь!")
async def cmd_help(msg: types.Message):
    await msg.answer("<i>🧐 Чем могу помочь?</i>", reply_markup=get_help_kb())


@router.callback_query(F.data == "msg_from_support_reply")
@router.message(F.text == "👨‍💻 Связаться с поддержкой")
async def contact_with_moder(event: Union[types.Message, types.CallbackQuery], state: FSMContext):

    message = event if isinstance(event, types.Message) else event.message

    if isinstance(event, types.CallbackQuery):
        await event.answer()
        await discard_draft(state)
        await state.clear()

    await message.answer(
        "<b>🐙 Напишите ваше сообщение.</b>\n<i>Оно будет отправлено модераторам.</i>", 
        reply_markup=get_back_kb()
    )
    await state.set_state(UserState.send_msg_to_moderation)
    

@router.message(UserState.send_msg_to_moderation)
async def proccess_user_msg_to_moderation(msg: types.Message, state: FSMContext, bot: Bot):

    if not msg.text:
        await msg.answer("<b>❌ Пожалуйста, отправьте текстовое сообщение.</b>")
        return
    
    if tg_len(msg.text) > MAX_SUPPORT_TEXT:
        await msg.answer(f"<b>❌ Слишком длинное сообщение.</b>\n<i>Максимум символов: {MAX_SUPPORT_TEXT}</i>")
        return

    if not support_limiter.allow(msg.from_user.id):
        await msg.answer(
            "<b>🐢 Слишком много сообщений подряд.</b>\n<i>Модераторы уже всё видят. Попробуй через несколько минут.</i>",
            reply_markup=get_main_reply_keyboard()
        )
        await state.clear()
        return

    user_text = html.quote(msg.text)
    user_name = html.quote(msg.from_user.full_name)
    user_link = f"tg://user?id={msg.from_user.id}"
    
    text_to_admin = (
        f"<b>♿ НОВОЕ СООБЩЕНИЕ ОТ <a href='{user_link}'>{user_name}</a>!</b>\n"
        f"<b>🆔 ID:</b> <code>{msg.from_user.id}</code>\n"
        f""
        f"<blockquote>{user_text}</blockquote>\n\n"
        f"<i>📋 Ответить:</i>\n"
        f"<code>/reply {msg.from_user.id} </code>"
    )
    
    try:
        await bot.send_message(chat_id=config.MODERATION_CHAT_ID, text=text_to_admin)
        await msg.answer("<b>🍄 Ваше сообщение отправлено модераторам.</b>", reply_markup=get_main_reply_keyboard())
    except TelegramAPIError:
        logger.exception("Не удалось передать сообщение в поддержку")
        await msg.answer("<b>❌ Ошибка отправки. Попробуйте позже.</b>", reply_markup=get_main_reply_keyboard())

    await state.clear()

@router.message(F.text == "❗ Правила для отправки постов")
async def rules_of_posts(message: types.Message):
    text = (
            "<b>❗ Правила для одобрения постов</b>\n\n"
            "<i>1. Фотки должны быть сделаны исключительно тобой, а не взяты с других ресурсов.\n"
            "2. Фото не должны иметь жёсткий провокационный/агрессивный характер — нельзя отправлять NSFW, свастики, фото с ярым политическим подтекстом и т.д.\n"
            "3. Постарайся не отправлять один и тот же пост.\n"
            "4. Если есть пара дублей, с которыми вы не можете определиться, отправляйте все — мы отберем!\n"
            "5. Отправляя медиа в этот канал, вы автоматически соглашаетесь, что они будут в публичном доступе.</i>"
        )

    await message.answer(text, reply_markup=get_main_reply_keyboard())
