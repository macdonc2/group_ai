"""SQLAlchemy model and store for images shown in chat replies.

Imported from `persistence/__init__.py` so `Base.metadata.create_all` at startup creates the
table; there is no migration tool in this project, so this is a new table.

A row is a checked, re-encoded copy of an image from a web page the chat agent read, kept
because a reply placed it (`adapters/outbound/llm/images.py`). The bytes are served by the API
to the owner only. The frontend's Content-Security-Policy allows images from this app only
(`img-src 'self' data: blob:`), so the browser never loads an address a web page or a model
supplied. The caption and source shown under the image come from this row, not from reply text.
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, LargeBinary, String, Text, delete
from sqlalchemy.orm import Mapped, mapped_column

from agent_system.adapters.outbound.persistence.database import Base


class ChatImageModel(Base):
    __tablename__ = "chat_images"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)         # random; the reply carries only this
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Not a foreign key: the turn that saves an image may be the one that creates the conversation.
    conversation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    content_type: Mapped[str] = mapped_column(String(20))                 # image/png or image/jpeg
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(10))                         # figure | photo
    caption: Mapped[str] = mapped_column(Text, default="")                # the source's own words, or ""
    alt: Mapped[str] = mapped_column(Text, default="")
    page_url: Mapped[str] = mapped_column(Text)                           # the page it was found on
    page_title: Mapped[str] = mapped_column(Text, default="")
    image_url: Mapped[str] = mapped_column(Text, default="")              # original file; "" for a PDF figure
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SQLAlchemyChatImageStore:
    """Saves placed images, each call in its own short session."""

    def __init__(self, session_factory: Callable[[], AbstractAsyncContextManager[Any]]) -> None:
        self._session_factory = session_factory

    async def save(self, images: list[dict[str, Any]]) -> None:
        async with self._session_factory() as session:
            session.add_all([ChatImageModel(**image) for image in images])
            await session.commit()


async def get_chat_image(session: Any, image_id: str, user_id: str) -> ChatImageModel | None:
    """The image, only for the user it was saved for."""
    row = await session.get(ChatImageModel, image_id)
    return row if row is not None and row.user_id == user_id else None


async def delete_conversation_images(session: Any, conversation_id: str) -> None:
    await session.execute(delete(ChatImageModel).where(ChatImageModel.conversation_id == conversation_id))
