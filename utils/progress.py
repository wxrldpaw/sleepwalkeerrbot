import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

logger = logging.getLogger(__name__)

BAR_LENGTH = 10
MIN_EDIT_INTERVAL = 1.0


def render_bar(done: int, total: int) -> str:
    share = min(done / total, 1) if total else 1
    filled = round(share * BAR_LENGTH)
    return f"{'▰' * filled}{'▱' * (BAR_LENGTH - filled)} {done}/{total}"


class ProgressMessage:
    def __init__(self, bot: Bot, chat_id: int, title: str, total: int):
        self.bot = bot
        self.chat_id = chat_id
        self.title = title
        self.total = total
        self._message_id: int | None = None
        self._last_text = ""
        self._last_edit = 0.0

    def _text(self, done: int, stage: str) -> str:
        return f"<b>{self.title}</b>\n{render_bar(done, self.total)}\n<i>{stage}</i>"

    async def __aenter__(self) -> "ProgressMessage":
        self._last_text = self._text(0, "Обрабатываю медиа")
        self._last_edit = time.monotonic()
        try:
            message = await self.bot.send_message(self.chat_id, self._last_text)
            self._message_id = message.message_id
        except TelegramAPIError as e:
            logger.info("Прогресс не показан: %s", e)
        return self

    async def update(self, done: int, stage: str) -> None:
        text = self._text(done, stage)
        now = time.monotonic()
        if self._message_id is None or text == self._last_text or now - self._last_edit < MIN_EDIT_INTERVAL:
            return
        self._last_text, self._last_edit = text, now
        try:
            await self.bot.edit_message_text(text, chat_id=self.chat_id, message_id=self._message_id)
        except TelegramAPIError as e:
            logger.info("Прогресс не обновлён: %s", e)

    async def __aexit__(self, *_) -> None:
        if self._message_id is None:
            return
        try:
            await self.bot.delete_message(self.chat_id, self._message_id)
        except TelegramAPIError as e:
            logger.info("Прогресс не удалён: %s", e)
