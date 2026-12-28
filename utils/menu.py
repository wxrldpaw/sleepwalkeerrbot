from aiogram.types import CallbackQuery, InlineKeyboardMarkup


async def edit_menu(query: CallbackQuery, text: str, keyboard: InlineKeyboardMarkup | None) -> None:
    await query.bot.edit_message_text(
        text, chat_id=query.message.chat.id, message_id=query.message.message_id, reply_markup=keyboard
    )
