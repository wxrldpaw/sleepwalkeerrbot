from aiogram import Bot, F, Router, html
from aiogram.filters import BaseFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State
from aiogram.types import CallbackQuery, ForceReply, Message, ReplyParameters

from config import config
from handlers.moderation import CanModerate
from keyboards.inline import AdminCallback
from states import ModeratorState
from utils.access import is_admin
from utils.admin_utils import refresh_card, remember_card
from utils.moderation import log_action, reject_post
from utils.post_service import get_post, transition
from utils.text import MAX_POST_CAPTION, tg_len

router = Router()
router.message.filter(F.chat.id == config.MODERATION_CHAT_ID)

MAX_REASON = 300


class AnswersPrompt(BaseFilter):
    async def __call__(self, message: Message, state: FSMContext) -> bool | dict:
        data = await state.get_data()
        reply = message.reply_to_message
        if not reply or reply.message_id != data.get("prompt_id") or not await is_admin(message.from_user.id):
            return False
        return {"post_id": data["mod_post_id"]}


async def ask(query: CallbackQuery, state: FSMContext, post_id: int, new_state: State, question: str) -> None:
    await remember_card(post_id, query.message.message_id)
    mention = f"<a href='tg://user?id={query.from_user.id}'>{html.quote(query.from_user.full_name)}</a>"
    prompt = await query.bot.send_message(
        config.MODERATION_CHAT_ID,
        f"{mention}, {question}",
        reply_markup=ForceReply(selective=True),
        reply_parameters=ReplyParameters(message_id=query.message.message_id, allow_sending_without_reply=True)
    )
    await state.set_state(new_state)
    await state.set_data({"mod_post_id": post_id, "prompt_id": prompt.message_id})
    await query.answer()


@router.callback_query(AdminCallback.filter(F.action == "rej_custom"), CanModerate())
async def ask_reject_reason(query: CallbackQuery, callback_data: AdminCallback, state: FSMContext):
    await ask(
        query, state, callback_data.post_id, ModeratorState.reject_reason,
        f"ответь на это сообщение причиной отказа для поста #{callback_data.post_id}."
    )


@router.message(ModeratorState.reject_reason, AnswersPrompt())
async def reject_with_reason(message: Message, state: FSMContext, bot: Bot, post_id: int):
    if not message.text or len(message.text) > MAX_REASON:
        await message.answer(f"<b>❌ Нужен текст до {MAX_REASON} символов.</b> Ответь на тот же вопрос ещё раз.")
        return

    await state.clear()
    error = await reject_post(bot, post_id, message.from_user, message.text)
    await message.answer(f"<b>❌ {error}</b>" if error else f"🔴 Пост #{post_id} отклонён.")


@router.callback_query(AdminCallback.filter(F.action == "edit"), CanModerate())
async def ask_new_caption(query: CallbackQuery, callback_data: AdminCallback, state: FSMContext):
    await ask(
        query, state, callback_data.post_id, ModeratorState.edit_caption,
        f"ответь на это сообщение новым текстом для поста #{callback_data.post_id}. Чтобы убрать текст, пришли «-»."
    )


@router.message(ModeratorState.edit_caption, AnswersPrompt())
async def edit_caption(message: Message, state: FSMContext, bot: Bot, post_id: int):
    if not message.text or tg_len(message.text) > MAX_POST_CAPTION:
        await message.answer(f"<b>❌ Нужен текст до {MAX_POST_CAPTION} символов.</b> Ответь на тот же вопрос ещё раз.")
        return

    await state.clear()
    remove = message.text.strip() == "-"
    values = {
        "caption": None if remove else message.text,
        "caption_html": None if remove else message.html_text,
    }

    post, _ = await get_post(post_id)
    if not post or post.status not in ("pending", "scheduled") or not await transition(
        post_id, (post.status,), post.status, **values
    ):
        await message.answer("<b>❌ Пост уже обработан.</b>")
        return

    await log_action("edit", message.from_user, post.user_id, post_id, f"Было: {post.caption or '(без текста)'}")
    await refresh_card(bot, post_id)
    await message.answer(f"✏️ Текст поста #{post_id} обновлён.")
