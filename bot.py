import asyncio
import os
import psutil
import logging
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from config import config
from database.core import engine, init_db
from database.fsm_storage import DatabaseStorage
from middleware.album import AlbumMiddleware
from middleware.menu_reset import MenuResetMiddleware
from middleware.throttling import ThrottlingMiddleware
from middleware.user_control import UserControlMiddleware
from middleware.no_admin_buttons import NoButtonsInAdminChatMiddleware
from handlers import errors, membership, submission, user_profile, my_posts, reactions, moderation, moderator_dialogs, moderator_commands, history, admin, help, other
from utils.backup import run_backups
from utils.schedule import run_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s"
)
logger = logging.getLogger(__name__)

background_tasks: list[asyncio.Task] = []

async def on_startup(bot: Bot):
    logger.info("Подключаюсь к базе данных...")
    await init_db()
    logger.info("База данных готова")
    background_tasks.append(asyncio.create_task(run_scheduler(bot)))
    background_tasks.append(asyncio.create_task(run_backups(bot)))

async def on_shutdown():
    for task in background_tasks:
        task.cancel()
    await asyncio.gather(*background_tasks, return_exceptions=True)
    await engine.dispose()

def create_dispatcher() -> Dispatcher:
    dp = Dispatcher(storage=DatabaseStorage())
    dp.include_router(errors.router)
    dp.include_router(membership.router)
    throttling = ThrottlingMiddleware()
    dp.message.outer_middleware(throttling)
    dp.callback_query.outer_middleware(throttling)
    dp.message.outer_middleware(UserControlMiddleware())
    dp.message.outer_middleware(MenuResetMiddleware())
    dp.message.outer_middleware(AlbumMiddleware())
    dp.callback_query.outer_middleware(UserControlMiddleware())
    dp.include_router(admin.owner_router)
    dp.include_router(user_profile.router)
    dp.include_router(my_posts.router)
    dp.include_router(reactions.router)
    dp.include_router(submission.router)
    dp.include_router(moderation.router)
    dp.include_router(moderator_dialogs.router)
    dp.include_router(moderator_commands.router)
    dp.include_router(history.router)
    dp.include_router(admin.router)
    dp.include_router(help.router)
    dp.include_router(other.router)

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)
    return dp

async def main():
    bot = Bot(
        token=config.BOT_TOKEN.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )
    process = psutil.Process(os.getpid())
    bot.session.middleware(NoButtonsInAdminChatMiddleware(config.MODERATION_CHAT_ID))

    dp = create_dispatcher()

    await bot.delete_webhook()
    logger.info("Бот запущен, RAM: %.2f MB. Ctrl+C для остановки.", process.memory_info().rss / 1024**2)
    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Бот остановлен пользователем.")
