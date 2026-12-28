import re
import unicodedata

MAX_POST_CAPTION = 850
MAX_SIGNATURE_NAME = 64
MAX_ALERT = 200
MAX_USER_ID = 2 ** 53

INVISIBLE_LETTERS = {"\u115f", "\u1160", "\u3164", "\uffa0", "\u2800"}
RESERVED_NAME = re.compile(
    r"\b(админ|администратор|администрация|модер|модератор|модерация|поддержка|"
    r"admin|administrator|moder|moderator|support)\b",
    re.IGNORECASE
)


def tg_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def cut_alert(text: str) -> str:
    while tg_len(text) > MAX_ALERT:
        text = text[:-2].rstrip("…") + "…"
    return text


def parse_user_id(value: str | None) -> int | None:
    value = (value or "").strip()
    if not value.isascii() or not value.isdigit() or len(value) > 16:
        return None
    user_id = int(value)
    return user_id if 0 < user_id <= MAX_USER_ID else None


def clean_name(value: str) -> str:
    return " ".join(value.split())


def is_visible(value: str) -> bool:
    return any(
        unicodedata.category(char)[0] in "LNPS" and char not in INVISIBLE_LETTERS
        for char in value
    )
