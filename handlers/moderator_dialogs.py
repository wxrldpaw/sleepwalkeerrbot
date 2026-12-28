from aiogram import Bot, F, Router, html
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import BaseFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, ReplyParameters

from config import config
from handlers.moderation import CanModerate
from keyboards.inline import AdminCallback, PromptCallback
from states import ModeratorState
from utils.access import is_admin
from utils.admin_utils import refresh_card, remember_card
from utils.moderation import log_action, reject_post
from utils.post_locks import acquire, busy_text, release
from utils.post_service import get_post, transition
from utils.text import MAX_POST_CAPTION, cut, tg_len

router = Router()
router.message.filter(F.chat.id == config.MODERATION_CHAT_ID)

MAX_REASON = 300
MAX_PREVIOUS = 1500


class AnswersPrompt(BaseFilter):
    async def __call__(self, message: Message, state: FSMContext) -> bool | dict:
        data = await state.get_data()
        reply = message.reply_to_message
        if not reply or reply.message_id != data.get("prompt_id") or not await is_admin(message.from_user.id):
            return False
        return {"post_id": data["mod_post_id"]}


async def remove_prompt(bot: Bot, prompt_id: int | None) -> None:
    if not prompt_id:
        return
    try:
        await bot.delete_message(config.MODERATION_CHAT_ID, prompt_id)
    except TelegramAPIError:
        pass


async def ask(query: CallbackQuery, state: FSMContext, post_id: int, new_state: State, question: str) -> None:
    await remember_card(post_id, query.message.message_id)
    await remove_prompt(query.bot, (await state.get_data()).get("prompt_id"))
    cancel = PromptCallback(owner_id=query.from_user.id, post_id=post_id).pack()
    mention = f"<a href='tg://user?id={query.from_user.id}'>{html.quote(query.from_user.full_name)}</a>"
    prompt = await query.bot.send_message(
        config.MODERATION_CHAT_ID,
        f"{mention}, {question}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="❌ Отмена", callback_data=cancel)
        ]]),
        reply_parameters=ReplyParameters(message_id=query.message.message_id, allow_sending_without_reply=True)
    )
    await state.set_state(new_state)
    await state.set_data({"mod_post_id": post_id, "prompt_id": prompt.message_id})
    await query.answer()


@router.callback_query(PromptCallback.filter())
async def cancel_prompt(query: CallbackQuery, callback_data: PromptCallback, state: FSMContext, bot: Bot):
    if callback_data.owner_id != query.from_user.id:
        await query.answer("Отменить может только тот, кто начал.", show_alert=True)
        return

    if (await state.get_data()).get("prompt_id") == query.message.message_id:
        await state.clear()
        release(callback_data.post_id, query.from_user.id)
    await remove_prompt(bot, query.message.message_id)
    await query.answer()


@router.callback_query(AdminCallback.filter(F.action == "rej_custom"), CanModerate())
async def ask_reject_reason(query: CallbackQuery, callback_data: AdminCallback, state: FSMContext):
    await ask(
        query, state, callback_data.post_id, ModeratorState.reject_reason,
        f"ответь на это сообщение причиной отказа для поста #post_{callback_data.post_id}."
    )


@router.message(ModeratorState.reject_reason, AnswersPrompt())
async def reject_with_reason(message: Message, state: FSMContext, bot: Bot, post_id: int):
    if not message.text or len(message.text) > MAX_REASON:
        await message.answer(f"<b>❌ Нужен текст до {MAX_REASON} символов.</b> Ответь на тот же вопрос ещё раз. #post_{post_id}")
        return

    await state.clear()
    await remove_prompt(bot, message.reply_to_message.message_id)
    if not acquire(post_id, message.from_user):
        await message.answer(html.quote(busy_text(post_id)))
        return

    error = await reject_post(bot, post_id, message.from_user, message.text)
    release(post_id, message.from_user.id)
    await message.answer(f"<b>❌ {error}</b> #post_{post_id}" if error else f"🔴 Пост #post_{post_id} отклонён.")


@router.callback_query(AdminCallback.filter(F.action == "edit"), CanModerate())
async def ask_new_caption(query: CallbackQuery, callback_data: AdminCallback, state: FSMContext):
    await ask(
        query, state, callback_data.post_id, ModeratorState.edit_caption,
        f"ответь на это сообщение новым текстом для поста #post_{callback_data.post_id}. Чтобы убрать текст, пришли «-»."
    )


@router.message(ModeratorState.edit_caption, AnswersPrompt())
async def edit_caption(message: Message, state: FSMContext, bot: Bot, post_id: int):
    if not message.text or tg_len(message.text) > MAX_POST_CAPTION:
        await message.answer(f"<b>❌ Нужен текст до {MAX_POST_CAPTION} символов.</b> Ответь на тот же вопрос ещё раз. #post_{post_id}")
        return

    await state.clear()
    await remove_prompt(bot, message.reply_to_message.message_id)
    if not acquire(post_id, message.from_user):
        await message.answer(html.quote(busy_text(post_id)))
        return

    remove = message.text.strip() == "-"
    values = {
        "caption": None if remove else message.text,
        "caption_html": None if remove else message.html_text,
    }

    post, _ = await get_post(post_id)
    updated = post is not None and post.status in ("pending", "scheduled") and await transition(
        post_id, (post.status,), post.status, **values
    )
    release(post_id, message.from_user.id)
    if not updated:
        await message.answer(f"<b>❌ Пост уже обработан.</b> #post_{post_id}")
        return

    await log_action("edit", message.from_user, post.user_id, post_id, f"Было: {post.caption or '(без текста)'}")
    await refresh_card(bot, post_id)
    previous = html.quote(cut(post.caption, MAX_PREVIOUS)) if post.caption else "(без текста)"
    await message.answer(
        f"✏️ Текст поста #post_{post_id} обновлён.\n\n<b>Было:</b>\n<blockquote expandable>{previous}</blockquote>"
    )
