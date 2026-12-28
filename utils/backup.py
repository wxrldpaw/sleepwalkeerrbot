import asyncio
import gzip
import logging
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from aiogram import Bot, html
from aiogram.types import FSInputFile

from config import config
from database.core import get_db_path, snapshot_db
from utils.moderation import notify_user
from utils.timefmt import LOCAL_TZ

logger = logging.getLogger(__name__)

MAX_FILE_SIZE = 50 * 1024 * 1024


def _compress(source: Path, target: Path) -> None:
    with source.open("rb") as src, gzip.open(target, "wb") as dst:
        shutil.copyfileobj(src, dst)


async def send_backup(bot: Bot) -> None:
    now = datetime.now(LOCAL_TZ)
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "bot.db"
        archive = Path(folder) / f"bot_database_{now:%Y-%m-%d_%H-%M}.db.gz"
        await snapshot_db(copy)
        await asyncio.to_thread(_compress, copy, archive)

        size = archive.stat().st_size
        if size > MAX_FILE_SIZE:
            raise RuntimeError(f"Архив базы весит {size / 1024 ** 2:.0f} МБ, а Telegram принимает до 50 МБ")

        await bot.send_document(
            config.ADMIN_ID,
            FSInputFile(archive),
            caption=f"📦 <b>Бэкап базы данных</b>\n📅 {now:%d.%m.%Y %H:%M} · {size / 1024:.0f} КБ",
            disable_notification=True
        )


def seconds_until_backup() -> float:
    now = datetime.now(LOCAL_TZ)
    target = now.replace(hour=config.BACKUP_HOUR, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target.timestamp() - now.timestamp()


async def run_backups(bot: Bot) -> None:
    if get_db_path() is None:
        logger.warning("Автобэкап работает только с SQLite")
        return
    while True:
        await asyncio.sleep(seconds_until_backup())
        try:
            await send_backup(bot)
        except Exception as e:
            logger.exception("Автобэкап не удался")
            await notify_user(bot, config.ADMIN_ID, f"⚠️ <b>Автобэкап не удался:</b> {html.quote(str(e))}")
        await asyncio.sleep(60)
