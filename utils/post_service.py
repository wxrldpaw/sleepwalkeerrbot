from sqlalchemy import update

from database.core import async_session_maker
from database.models import Post, User


async def transition(post_id: int, from_statuses: tuple[str, ...], to_status: str, **values) -> bool:
    async with async_session_maker() as session:
        result = await session.execute(
            update(Post)
            .where(Post.id == post_id, Post.status.in_(from_statuses))
            .values(status=to_status, **values)
        )
        await session.commit()
        return result.rowcount == 1


async def get_post(post_id: int) -> tuple[Post | None, User | None]:
    async with async_session_maker() as session:
        post = await session.get(Post, post_id)
        author = await session.get(User, post.user_id) if post else None
        return post, author
