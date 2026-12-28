import asyncio
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import Message


class AlbumMiddleware(BaseMiddleware):
    def __init__(self, latency: float = 1.0):
        self.latency = latency
        self.albums: dict[tuple[int, str], list[Message]] = {}

    async def __call__(self, handler, event: Message, data: dict[str, Any]) -> Any:
        if not event.media_group_id:
            return await handler(event, data)

        key = (event.chat.id, event.media_group_id)
        if key in self.albums:
            self.albums[key].append(event)
            return None

        album = self.albums[key] = [event]
        try:
            received = 0
            while received != len(album):
                received = len(album)
                await asyncio.sleep(self.latency)
        finally:
            del self.albums[key]

        data["album"] = sorted(album, key=lambda message: message.message_id)
        return await handler(event, data)
