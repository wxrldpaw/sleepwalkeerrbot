import logging
import time
import traceback
from aiogram import Router, Bot, html
from aiogram.types import BufferedInputFile, ErrorEvent
from config import config

logger = logging.getLogger(__name__)
router = Router()

REPEAT_INTERVAL = 300
_last_reports: dict[tuple, float] = {}


def _is_repeat(exception: BaseException) -> bool:
    frames = traceback.extract_tb(exception.__traceback__)
    place = (frames[-1].filename, frames[-1].lineno) if frames else None
    key = (type(exception), place)
    now = time.monotonic()
    if key in _last_reports and now - _last_reports[key] < REPEAT_INTERVAL:
        return True
    _last_reports[key] = now
    return False


@router.errors()
async def error_handler(event: ErrorEvent, bot: Bot):
    exception = event.exception
    logger.error("Ошибка при обработке апдейта", exc_info=exception)

    if _is_repeat(exception):
        return

    tb_lines = traceback.format_exception(type(exception), exception, exception.__traceback__)
    token = config.BOT_TOKEN.get_secret_value()
    tb_text = "".join(tb_lines).replace(token, "***")

    update_info = "Не удалось определить апдейт"
    if event.update.message:
        msg = event.update.message
        sender = f"{html.quote(msg.from_user.full_name)} ({msg.from_user.id})" if msg.from_user else "неизвестно"
        update_info = f"💬 Сообщение от {sender}: {html.quote(msg.text or '')}"
    elif event.update.callback_query:
        call = event.update.callback_query
        update_info = f"🔘 Коллбэк от {html.quote(call.from_user.full_name)} ({call.from_user.id}): {html.quote(call.data or '')}"

    error_message = (
        f"🚨 ПРОИЗОШЛА ОШИБКА В БОТЕ!\n"
        f"➖➖➖➖➖➖➖➖➖➖\n"
        f"🔍 Контекст: {update_info}\n\n"
        f"❌ Тип ошибки:{html.quote(type(exception).__name__)}\n"
        f"💬 Описание: {html.quote(str(exception).replace(token, '***'))}\n\n"
        f"📋 Стек вызовов:"
    )

    try:
        if len(error_message) + len(tb_text) < 4000:
            await bot.send_message(
                chat_id=config.MODERATION_CHAT_ID,
                text=f"{error_message}\n<pre><code class='language-python'>{html.quote(tb_text)}</code></pre>"
            )
        else:
            full_log = f"{error_message.replace('<b>', '').replace('</b>', '')}\n\n{tb_text}"
            file_data = BufferedInputFile(full_log.encode('utf-8'), filename="error_log.txt")

            await bot.send_document(
                chat_id=config.MODERATION_CHAT_ID,
                document=file_data,
                caption=f"🚨 <b>Критическая ошибка:</b> {html.quote(type(exception).__name__)}. Вывод слишком длинный, логи прикреплены файлом."
            )
    except Exception:
        logger.exception("Не удалось отправить лог ошибки в чат")
