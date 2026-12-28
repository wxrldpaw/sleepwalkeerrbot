from aiogram.types import ReplyKeyboardMarkup, KeyboardButton

HIDE_PROFILE = "🙈 Скрыть профиль"
SHOW_PROFILE = "👁 Показать профиль"


MENU_BUTTONS = {
    "👤 Профиль",
    "✝️ Нужна помощь!",
    "❗ Правила для отправки постов",
    "👨‍💻 Связаться с поддержкой",
    "📋 Мои посты",
    "👤 Изменить имя",
    "✏️ Изменить описание",
    HIDE_PROFILE,
    SHOW_PROFILE,
    "⬅️ Назад",
    "❌ Вернуться в меню",
}

def get_help_kb():
     return ReplyKeyboardMarkup(keyboard=[
          [KeyboardButton(text="❗ Правила для отправки постов")],
          [KeyboardButton(text="👨‍💻 Связаться с поддержкой")],
          [KeyboardButton(text="⬅️ Назад")]
     ],
          resize_keyboard=True
     )

def get_skip_cancel_kb():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➡️ Пропустить"), KeyboardButton(text="❌ Отмена")]
        ],
        resize_keyboard=True
    )

def get_confirm_kb():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🚀 Отправить"), KeyboardButton(text="❌ Отмена")]
        ],
        resize_keyboard=True,
        one_time_keyboard=True
    )

def get_back_kb():
          return ReplyKeyboardMarkup(keyboard=[
          [KeyboardButton(text="⬅️ Назад")]
     ],
          resize_keyboard=True
     )

def get_edit_profile_kb(is_hidden: bool = False):
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📋 Мои посты")],
            [
                KeyboardButton(text="👤 Изменить имя"),
                KeyboardButton(text="✏️ Изменить описание"),
            ],
            [KeyboardButton(text=SHOW_PROFILE if is_hidden else HIDE_PROFILE)],
            [KeyboardButton(text="⬅️ Назад")],
        ],
        resize_keyboard=True,
    )

def get_back_to_menu_kb():
        return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="❌ Вернуться в меню")]
        ], resize_keyboard=True
    )

def get_main_reply_keyboard():
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="👤 Профиль"),
                KeyboardButton(text="✝️ Нужна помощь!")
            ]
        ],
        resize_keyboard=True,
        is_persistent=True
    )
    return keyboard
