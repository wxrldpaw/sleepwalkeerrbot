from datetime import datetime
from typing import Optional
from sqlalchemy import BigInteger, String, Text, DateTime, ForeignKey, JSON, text
from sqlalchemy.orm import Mapped, mapped_column, relationship, DeclarativeBase
from sqlalchemy.ext.asyncio import AsyncAttrs

class Base(AsyncAttrs, DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str] = mapped_column(String(255))
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    banned_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    banned_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    posts: Mapped[list["Post"]] = relationship(back_populates="author")
    ban_logs: Mapped[list["BanLog"]] = relationship(back_populates="user")
    is_admin: Mapped[bool] = mapped_column(default=False)
    is_hidden: Mapped[bool] = mapped_column(default=False, server_default=text("0"))
    is_bot_blocked: Mapped[bool] = mapped_column(default=False, server_default=text("0"))

class BanLog(Base):
    __tablename__ = "ban_logs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"))
    user_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    user_username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    banned_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    banned_by_admin_id: Mapped[int] = mapped_column(BigInteger)
    banned_by_admin_name: Mapped[str] = mapped_column(String(255))
    banned_by_admin_username: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)

    ban_time: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="ban_logs")

class Post(Base):
    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), index=True)
    media_group_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    caption: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    caption_html: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reject_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    media_content: Mapped[list] = mapped_column(JSON, default=list)
    channel_message_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    moderation_message_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reactions: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    reactions_notified: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    author: Mapped["User"] = relationship(back_populates="posts")


class ModLog(Base):
    __tablename__ = "mod_logs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    action: Mapped[str] = mapped_column(String(20))
    admin_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    admin_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    user_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True, index=True)
    post_id: Mapped[Optional[int]] = mapped_column(nullable=True)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)


class MediaFingerprint(Base):
    __tablename__ = "media_fingerprints"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"), index=True)
    file_unique_id: Mapped[str] = mapped_column(String(64), index=True)
    phash: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)


class FsmState(Base):
    __tablename__ = "fsm_states"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    state: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
