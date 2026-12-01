"""Images shown in chat replies: the saved copy and what is known about it.

A reply carries only an image's id (`/api/v1/chat-images/<id>`, built in
`adapters/outbound/llm/images.py`). The chat UI asks here for the caption and source, and for
the bytes. Both answers are for the owner only; anyone else gets a 404, the same as for an id
that does not exist.
"""

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel

from agent_system.adapters.inbound.api.dependencies import CurrentUserId, SessionDep
from agent_system.adapters.outbound.persistence.chat_image_models import (
    ChatImageModel,
    get_chat_image,
)

router = APIRouter(prefix="/chat-images", tags=["chat-images"])


class ChatImageRead(BaseModel):
    id: str
    kind: str            # "figure" | "photo"
    caption: str         # the source's own caption or alt text; "" when the page gave none
    alt: str
    page_url: str
    page_title: str
    width: int
    height: int


async def _owned(image_id: str, user_id: str, session: SessionDep) -> ChatImageModel:
    row = await get_chat_image(session, image_id, user_id) if len(image_id) == 32 else None
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    return row


@router.get("/{image_id}", response_model=ChatImageRead)
async def get_image_details(image_id: str, current_user_id: CurrentUserId, session: SessionDep) -> ChatImageRead:
    row = await _owned(image_id, str(current_user_id), session)
    return ChatImageRead(id=row.id, kind=row.kind, caption=row.caption, alt=row.alt, page_url=row.page_url,
                         page_title=row.page_title, width=row.width, height=row.height)


@router.get("/{image_id}/file")
async def get_image_file(image_id: str, current_user_id: CurrentUserId, session: SessionDep) -> Response:
    row = await _owned(image_id, str(current_user_id), session)
    # The stored type is one of two this app wrote itself; the headers make sure a browser that
    # is sent straight to this address shows a picture and nothing else.
    media_type = row.content_type if row.content_type in ("image/png", "image/jpeg") else "application/octet-stream"
    return Response(content=row.content, media_type=media_type, headers={
        "Cache-Control": "private, max-age=31536000, immutable",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Content-Disposition": "inline",
    })
