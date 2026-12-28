from aiogram import Bot, F, Router, html
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from database.models import Post
from keyboards.inline import MyPostCallback, get_post_link
from utils.admin_utils import refresh_card
from utils.channel_utils import post_caption_html
from utils.post_service import get_post, transition
from utils.timefmt import format_local

router = Router()


def describe(post: Post) -> str:
    match post.status:
        case "scheduled":
            status = "🕓 В очереди на публикацию"
            if post.scheduled_at:
                status += f", выйдет {format_local(post.scheduled_at)}"
        case "approved":
            status = "🟢 Опубликован"
            if post.reactions:
                status += f"\n❤️ Реакций: {post.reactions}"
        case "rejected":
            status = "🔴 Отклонён"
            if post.reject_reason:
                status += f"\n📝 Причина: {html.quote(post.reject_reason)}"
        case "withdrawn":
            status = "↩️ Отозван тобой"
        case _:
            status = "⏳ На проверке у модераторов"

    return (
        f"<b>📄 Пост #{post.id}</b>\n"
        f"Отправлен {format_local(post.created_at)}, файлов: {len(post.media_content)}\n\n"
        f"{status}\n\n{post_caption_html(post) or '<i>(Без текста)</i>'}"
    )


def post_keyboard(post: Post) -> InlineKeyboardMarkup:
    rows = []
    if post.status in ("pending", "scheduled"):
        rows.append([InlineKeyboardButton(
            text="🗑 Отозвать пост", callback_data=MyPostCallback(action="withdraw", post_id=post.id).pack()
        )])
    link = get_post_link(post.channel_message_id)
    if link:
        rows.append([InlineKeyboardButton(text="↗️ Перейти к посту", url=link)])
    rows.append([InlineKeyboardButton(text="⬅️ К списку", callback_data=f"user_posts_{post.user_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(MyPostCallback.filter(F.action.in_({"view", "withdraw"})))
async def show_my_post(query: CallbackQuery, callback_data: MyPostCallback, bot: Bot):
    post, _ = await get_post(callback_data.post_id)
    if not post or post.user_id != query.from_user.id or post.status == "draft":
        await query.answer("Пост не найден", show_alert=True)
        return

    notice = None
    if callback_data.action == "withdraw":
        if await transition(post.id, ("pending", "scheduled"), "withdrawn", scheduled_at=None):
            await refresh_card(bot, post.id)
            notice = "↩️ Пост отозван"
        else:
            notice = "Поздно: пост уже обработан"
        post, _ = await get_post(post.id)

    try:
        await query.message.edit_text(describe(post), reply_markup=post_keyboard(post))
    except TelegramBadRequest:
        pass
    await query.answer(notice)
