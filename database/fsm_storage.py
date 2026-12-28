from collections.abc import Mapping
from typing import Any

from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError

from database.core import async_session_maker
from database.models import FsmState


class DatabaseStorage(BaseStorage):
    @staticmethod
    def _key(key: StorageKey) -> str:
        parts = (key.bot_id, key.chat_id, key.user_id, key.thread_id or 0,
                 key.business_connection_id or "", key.destiny)
        return ":".join(map(str, parts))

    async def _save(self, key: StorageKey, **values: Any) -> None:
        row_key = self._key(key)
        stmt = update(FsmState).where(FsmState.key == row_key).values(**values)

        async with async_session_maker() as session:
            result = await session.execute(stmt)
            if result.rowcount == 0 and any(values.values()):
                session.add(FsmState(key=row_key, **values))
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                await session.execute(stmt)
                await session.commit()

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        await self._save(key, state=state.state if isinstance(state, State) else state)

    async def get_state(self, key: StorageKey) -> str | None:
        async with async_session_maker() as session:
            row = await session.get(FsmState, self._key(key))
            return row.state if row else None

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        await self._save(key, data=dict(data))
        if not data:
            async with async_session_maker() as session:
                await session.execute(
                    delete(FsmState).where(FsmState.key == self._key(key), FsmState.state.is_(None))
                )
                await session.commit()

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        async with async_session_maker() as session:
            row = await session.get(FsmState, self._key(key))
            return dict(row.data or {}) if row else {}

    async def close(self) -> None:
        pass
