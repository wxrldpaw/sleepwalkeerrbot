from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters.callback_data import CallbackData

from config import config
from database.models import Post

class AdminCallback(CallbackData, prefix="admin"):
    action: str
    post_id: int

class AdminToggleCallback(CallbackData, prefix="admin_toggle"):
    user_id: int
    action: str

class PromptCallback(CallbackData, prefix="modprompt"):
    owner_id: int
    post_id: int

class QueueCallback(CallbackData, prefix="modqueue"):
    action: str
    owner_id: int
    page: int
    post_id: int = 0

class MyPostCallback(CallbackData, prefix="mypost"):
    action: str
    post_id: int

def get_profile_kb(target_user_id: int, target_is_admin: bool, viewer_id: int) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton(
                text="📋 Посты пользователя",
                callback_data=f"user_posts_{target_user_id}"
            )
        ]
    ]

    if viewer_id == config.ADMIN_ID:
        if target_is_admin:
            keyboard.append([
                InlineKeyboardButton(
                    text="❌ Снять права админа",
                    callback_data=AdminToggleCallback(user_id=target_user_id, action="demote").pack()
                )
            ])
        else:
            keyboard.append([
                InlineKeyboardButton(
                    text="👑 Назначить админом",
                    callback_data=AdminToggleCallback(user_id=target_user_id, action="promote").pack()
                )
            ])

    return InlineKeyboardMarkup(inline_keyboard=keyboard)

def card_button(text: str, action: str, post_id: int) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=AdminCallback(action=action, post_id=post_id).pack())

def get_card_keyboard(post: Post) -> InlineKeyboardMarkup | None:
    if post.status == "approved":
        return get_post_link_kb(post.channel_message_id)
    if post.status not in ("pending", "scheduled", "publishing"):
        return None

    if post.status == "scheduled":
        publish_row = [card_button("🚀 Опубликовать сейчас", "approve", post.id), card_button("↩️ Из очереди", "unqueue", post.id)]
    else:
        publish_row = [card_button("✅ Сразу", "approve", post.id), card_button("🕓 В очередь", "queue", post.id)]

    return InlineKeyboardMarkup(inline_keyboard=[
        publish_row,
        [card_button("❌ Отклонить", "reject", post.id)],
        [card_button("✏️ Текст", "edit", post.id), card_button("👤", "profile", post.id), card_button("🔨", "ban_menu", post.id)],
    ])

def get_reject_keyboard(post_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [card_button("🔞 NSFW", "rej_nsfw", post_id), card_button("♻️ Дубль", "rej_dup", post_id)],
        [card_button("📉 Низкое качество", "rej_quality", post_id), card_button("✍️ Своя причина", "rej_custom", post_id)],
        [card_button("❌ Без причины", "rej_none", post_id)],
        [card_button("⬅️ Назад", "back", post_id)],
    ])

def get_ban_keyboard(post_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            card_button("1 день", "ban_1d", post_id),
            card_button("7 дней", "ban_7d", post_id),
            card_button("30 дней", "ban_30d", post_id),
        ],
        [card_button("💀 Навсегда", "ban_perm", post_id)],
        [card_button("⬅️ Нет, отмена", "back", post_id)],
    ])

def get_post_link(channel_message_id: int | None) -> str | None:
    if not channel_message_id or not config.CHANNEL_USERNAME:
        return None
    return f"https://t.me/{config.CHANNEL_USERNAME}/{channel_message_id}"

def get_post_link_kb(channel_message_id: int | None) -> InlineKeyboardMarkup | None:
    link = get_post_link(channel_message_id)
    if not link:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="↗️ Перейти к посту", url=link)]
    ])

def get_github_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="🐈 Исходный код на GitHub",
                url="https://github.com/wxrldpaw/sleepwalkeerrbot"
            )
        ]
    ])

def get_reply_to_moder_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
    [
        InlineKeyboardButton(
            text="✍️ Ответить",
            callback_data="msg_from_support_reply"
            )
        ]
    ])
