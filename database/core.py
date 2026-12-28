import asyncio
import logging
import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from config import config
from database.models import Base

logger = logging.getLogger(__name__)

engine = create_async_engine(url=config.DB_URL)

async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def get_db_path() -> Path | None:
    if engine.url.get_backend_name() != "sqlite" or not engine.url.database:
        return None
    return Path(engine.url.database)


def _copy_sqlite(source: Path, target: Path) -> None:
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)


async def snapshot_db(target: Path) -> None:
    source = get_db_path()
    if source is None or not source.exists():
        raise FileNotFoundError(f"Файл базы данных не найден: {source}")
    await asyncio.to_thread(_copy_sqlite, source, target)


def _alembic_config(connection=None) -> Config:
    alembic_config = Config()
    alembic_config.set_main_option(
        "script_location", str(Path(__file__).resolve().parent.parent / "migrations")
    )
    alembic_config.attributes["connection"] = connection
    return alembic_config


def _current_revision(connection) -> tuple[bool, str | None]:
    has_tables = inspect(connection).has_table("users")
    return has_tables, MigrationContext.configure(connection).get_current_revision()


def _migrate(connection) -> None:
    alembic_config = _alembic_config(connection)
    has_tables, revision = _current_revision(connection)

    if not has_tables:
        Base.metadata.create_all(connection)
        command.stamp(alembic_config, "head")
        return

    if revision is None:
        columns = {column["name"] for column in inspect(connection).get_columns("users")}
        if "is_admin" in columns:
            command.stamp(alembic_config, "2b8ac5206fbd")
        elif "banned_reason" in columns:
            command.stamp(alembic_config, "53108c76cc8e")

    command.upgrade(alembic_config, "head")


async def init_db():
    head = ScriptDirectory.from_config(_alembic_config()).get_current_head()
    async with engine.connect() as conn:
        has_tables, revision = await conn.run_sync(_current_revision)

    if has_tables and revision == head:
        return

    db_path = get_db_path()
    if has_tables and db_path is not None:
        backup_path = db_path.with_name(f"{db_path.name}.before-{head}")
        if not backup_path.exists():
            await snapshot_db(backup_path)
            logger.info("Копия базы перед миграцией: %s", backup_path)

    async with engine.begin() as conn:
        await conn.run_sync(_migrate)
    logger.info("База данных обновлена до ревизии %s", head)
