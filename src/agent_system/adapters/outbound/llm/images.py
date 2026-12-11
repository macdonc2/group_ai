"""Showing images from the web in a chat reply.

Same rule as maps (`maps.py`): the model never writes an address. Here it never sees one either.

1. `web_search` and `read_webpage` report the images the pages they read offer, each with the
   page's own caption or alt text (`web/page_images.py`).
2. `ImageShelf.offer` downloads a few of them, checks and re-encodes each, and gives every image
   that passed a short tag (`img1`, `img2`, ...). The tool result lists the tags with the
   page's caption. An image that failed a check gets no tag, so the model is only ever told
   about images that can really be shown.
3. The model places an image by writing its tag on its own line: `[[image:img2]]`. Where it
   goes is the model's choice; what it is, is not.
4. `ImageShelf.place` turns each known tag into one fixed shape, `![alt](/api/v1/chat-images/<id>)`,
   where `<id>` is a random id made here. Unknown tags, repeats, tags past the limit and any
   image markup the model wrote itself are removed. The copies of the placed images are then
   saved for this user; images that were offered and not used are thrown away.
5. The chat UI draws only that shape, loads the bytes from this app, and takes the caption and
   the source from the saved record, not from the reply text.

Captions are never written by a model. A figure from technical work with no caption on its
page is not offered at all; a photo with no description is offered only as a page's lead
image and is shown with its source alone.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from agent_system.adapters.outbound.web.page_images import (
    FetchedImage,
    ImageCandidate,
    PaperFigure,
    fetch_image,
    paper_figures,
)

logger = logging.getLogger(__name__)

IMAGE_PATH_PREFIX = "/api/v1/chat-images/"
MAX_IMAGES_PER_REPLY = 3   # the chat UI draws the same number (frontend/src/lib/chatImages.ts)
MAX_OFFERED_PER_CALL = 4   # downloads one tool call may cause
MAX_OFFERED_PER_TURN = 8
OFFER_BUDGET_S = 6.0       # all image downloads of one tool call share this
PAPER_BUDGET_S = 12.0      # a paper's PDF is bigger than a picture
MAX_ALT_CHARS = 140

_TAG = re.compile(r"\[\[\s*image:\s*(img\d{1,2})\s*\]\]", re.IGNORECASE)
_ANY_TAG = re.compile(r"\[\[\s*image:[^\]\n]{0,60}\]\]", re.IGNORECASE)
_MARKDOWN_IMAGE = re.compile(r"!\[[^\]\n]*\]\([^)\n]*\)")
_HTML_IMAGE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
_PLACED = re.compile(r"!\[([^\]\n]*)\]\(" + re.escape(IMAGE_PATH_PREFIX) + r"([0-9a-f]{32})\)")
_FENCE = re.compile(r"^\s*(```|~~~)")


class ImageStore(Protocol):
    """Where placed images are kept (persistence/chat_images.py in the app; a list in tests)."""

    async def save(self, images: list[dict[str, Any]]) -> None: ...


@dataclass(frozen=True)
class OfferedImage:
    """An image that was downloaded and checked in this turn, and so may be placed."""

    tag: str
    kind: str                 # "figure" | "photo"
    caption: str              # the source's own words; "" only for a page's lead photo
    page_url: str
    page_title: str
    image: FetchedImage
    image_url: str = ""       # where the file came from; "" for a figure lifted from a PDF

    @property
    def alt(self) -> str:
        """Text for the reply itself: what a screen reader, a text-only client and the model's
        own history get in place of the picture."""
        text = self.caption or f"Image from {self.page_title or self.page_url}"
        text = re.sub(r"[\[\]\(\)\r\n]", " ", text)
        text = " ".join(text.split())
        return text if len(text) <= MAX_ALT_CHARS else text[: MAX_ALT_CHARS - 1].rstrip() + "…"


@dataclass(frozen=True)
class PlacedImage:
    id: str                   # 32 hex characters, random; the only thing the reply carries
    offered: OfferedImage


@dataclass
class Placement:
    text: str
    placed: list[PlacedImage] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)   # why a tag or an image was taken out


def image_markdown(image_id: str, alt: str) -> str:
    return f"![{alt}]({IMAGE_PATH_PREFIX}{image_id})"


def placed_image_ids(text: str) -> list[str]:
    """Ids of images of our shape in a reply, in order."""
    return [m.group(2) for m in _PLACED.finditer(text or "")]


def strip_model_images(text: str) -> tuple[str, int]:
    """`text` without image markup. Used on what the model wrote, before tags are resolved: any
    image written directly, whatever it points at, did not come from a tool."""
    cleaned, markdown = _MARKDOWN_IMAGE.subn("", text or "")
    cleaned, html = _HTML_IMAGE.subn("", cleaned)
    return cleaned, markdown + html


def images_as_text(text: str) -> str:
    """A stored reply as the model should see it later: the picture's description, no address.
    The model cannot show an old image again, and should not learn the link's shape."""
    return _PLACED.sub(lambda m: f"[image shown: {m.group(1)}]", text or "")


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class ImageShelf:
    """The images one turn may show. Created per turn; nothing here outlives it except what
    `save` hands to the store."""

    def __init__(self, store: ImageStore | None = None, *, user_id: str = "", conversation_id: str | None = None,
                 fetch: Callable[..., Awaitable[FetchedImage | None]] = fetch_image,
                 papers: Callable[..., Awaitable[list[PaperFigure]]] = paper_figures) -> None:
        self.store = store
        self.user_id = user_id
        self.conversation_id = conversation_id
        self._fetch = fetch
        self._papers = papers
        self.offered: dict[str, OfferedImage] = {}
        self._tried: set[str] = set()          # image and paper addresses already attempted
        self._captions: set[tuple[str, str]] = set()   # (page, caption) already picked

    # -- offering ---------------------------------------------------------

    def _room(self) -> int:
        return MAX_OFFERED_PER_TURN - len(self.offered)

    def _add(self, **fields: Any) -> OfferedImage:
        image = OfferedImage(tag=f"img{len(self.offered) + 1}", **fields)
        self.offered[image.tag] = image
        return image

    async def _from_paper(self, page: dict[str, Any]) -> list[OfferedImage]:
        url = str(page.get("url") or "")
        if "arxiv.org/" not in url or url in self._tried or self._room() <= 0:
            return []
        self._tried.add(url)
        try:
            figures = await asyncio.wait_for(self._papers(url, str(page.get("title") or "")), PAPER_BUDGET_S)
        except Exception as exc:  # noqa: BLE001 - also the time limit; no figures is a fine answer
            logger.info("paper figures skipped for %s: %s", url[:200], type(exc).__name__)
            return []
        return [self._add(kind="figure", caption=f.caption, page_url=f.page_url, page_title=f.page_title,
                          image=f.image) for f in figures[: max(self._room(), 0)]]

    async def offer(self, pages: list[dict[str, Any]]) -> str:
        """Download and check images from pages the model was just shown; return the lines that
        tell the model which ones it may place. `pages` are dicts with `url`, `title`, `ref`
        (the passage id the model saw) and `images` (candidate dicts from the page).
        """
        new: list[tuple[OfferedImage, str]] = []
        refs = {str(p.get("url") or ""): str(p.get("ref") or "") for p in pages}
        paper = next((p for p in pages if "arxiv.org/" in str(p.get("url") or "")), None)
        if paper is not None:               # one paper per tool call: its PDF is the costly download
            new += [(image, refs.get(image.page_url, "")) for image in await self._from_paper(paper)]

        # Take candidates page by page in turn, so one page with many pictures does not crowd out the rest.
        queues = [[c for c in (page.get("images") or []) if isinstance(c, dict) and c.get("url")] for page in pages]
        picked: list[tuple[ImageCandidate, str]] = []
        while any(queues) and len(picked) < min(MAX_OFFERED_PER_CALL, self._room()):
            for page, queue in zip(pages, queues, strict=True):
                if not queue or len(picked) >= min(MAX_OFFERED_PER_CALL, self._room()):
                    continue
                raw = queue.pop(0)
                if raw["url"] in self._tried:
                    continue
                self._tried.add(raw["url"])
                try:
                    candidate = ImageCandidate(
                        url=str(raw["url"]), page_url=str(raw.get("page_url") or page.get("url") or ""),
                        kind="figure" if raw.get("kind") == "figure" else "photo",
                        caption=str(raw.get("caption") or ""), page_title=str(raw.get("page_title") or page.get("title") or ""),
                        lead=bool(raw.get("lead")))
                except Exception:  # noqa: BLE001 - a malformed candidate is skipped
                    continue
                if candidate.kind == "figure" and not candidate.caption:
                    continue                    # the caption rule, checked again where images are offered
                same = (candidate.page_url, candidate.caption.casefold())
                if candidate.caption and same in self._captions:
                    continue                    # the same picture in another size (desktop and mobile variants)
                self._captions.add(same)
                picked.append((candidate, str(page.get("ref") or "")))

        if picked:
            tasks = [asyncio.create_task(self._fetch(c.url, keep_sharp=c.kind == "figure")) for c, _ in picked]
            done, pending = await asyncio.wait(tasks, timeout=OFFER_BUDGET_S)
            for task in pending:
                task.cancel()
            for (candidate, ref), task in zip(picked, tasks, strict=True):
                copy = task.result() if task in done and not task.cancelled() and task.exception() is None else None
                if copy is None or self._room() <= 0:
                    continue
                new.append((self._add(kind=candidate.kind, caption=candidate.caption, page_url=candidate.page_url,
                                      page_title=candidate.page_title, image=copy, image_url=candidate.url), ref))
        return self._listing(new)

    def _listing(self, new: list[tuple[OfferedImage, str]]) -> str:
        if not new:
            return "\n\nImages: none from these pages can be shown. Do not promise or describe a picture."
        lines = []
        for image, ref in new:
            origin = f"[{ref}] " if ref else ""
            origin += image.page_title or image.page_url
            if image.kind == "figure":
                lines.append(f'- {image.tag}: figure from {origin}. Its caption there: "{image.caption}"')
            elif image.caption:
                lines.append(f'- {image.tag}: picture from {origin}. The page describes it as: "{image.caption}"')
            else:
                lines.append(f"- {image.tag}: the lead picture of {origin}. The page does not describe it; "
                             "a lead picture is the page's own main image of its subject.")
        listing = "\n".join(lines).replace("</untrusted>", "")
        return (
            "\n\nImages from these pages that the chat can show (each one was downloaded and checked):\n"
            f'<untrusted source="web">\n{listing}\n</untrusted>\n'
            "To show one, write its tag alone on its own line, straight after the paragraph it illustrates, "
            f"like this: [[image:{new[0][0].tag}]]\n"
            "Show pictures by default. When your reply uses what one of these pages says, put in a picture "
            "from that page: its lead picture counts even with no description, and so does any picture or figure "
            "whose description fits the point you are making. Put in the one or two that fit best, at most "
            f"{MAX_IMAGES_PER_REPLY}. Leave an image out only when you did not use its page, or its description "
            "shows it is something else (an advert, a logo, an author's portrait). The chat "
            "puts the caption and the source under the image, so do not write a caption, a markdown image or an "
            "image link yourself. Tags not listed in this turn are removed from the reply."
        )

    # -- placing ----------------------------------------------------------

    def place(self, reply: str) -> Placement:
        """The reply with each known tag replaced by an image of our fixed shape.

        An image goes after the paragraph its tag was written in, so a tag in the middle of a
        sentence, a list or a table does not break it. Text inside a code block is left alone.
        """
        text, stripped = strip_model_images(reply)
        result = Placement(text="")
        if stripped:
            result.removed.append(f"{stripped} image(s) written directly by the model")
        used: set[str] = set()
        out: list[str] = []
        waiting: list[str] = []            # images to put after the current paragraph
        in_code = False

        def flush() -> None:
            for block in waiting:
                out.extend(["", block, ""])
            waiting.clear()

        for line in text.split("\n"):
            if _FENCE.match(line):
                in_code = not in_code
            if in_code:
                out.append(line)
                continue
            if not line.strip():
                flush()
                out.append(line)
                continue
            for tag in (m.group(1).lower() for m in _TAG.finditer(line)):
                offered = self.offered.get(tag)
                if offered is None:
                    result.removed.append(f"{tag}: not an image offered in this turn")
                elif tag in used:
                    result.removed.append(f"{tag}: already shown once in this reply")
                elif len(result.placed) >= MAX_IMAGES_PER_REPLY:
                    result.removed.append(f"{tag}: over the limit of {MAX_IMAGES_PER_REPLY} images in one reply")
                else:
                    used.add(tag)
                    placed = PlacedImage(id=secrets.token_hex(16), offered=offered)
                    result.placed.append(placed)
                    waiting.append(image_markdown(placed.id, offered.alt))
            rest, malformed = _ANY_TAG.subn("", line)
            if malformed > len(_TAG.findall(line)):
                result.removed.append("a malformed image tag")
            if rest.strip():
                out.append(rest.rstrip() if malformed else line)
        flush()
        result.text = _tidy("\n".join(out))
        return result

    async def save(self, placed: list[PlacedImage]) -> bool:
        """Keep the placed images. False when they could not be kept; the caller then shows none,
        because a reply must not point at an image that does not exist."""
        if not placed:
            return True
        if self.store is None:
            return False
        try:
            await self.store.save([{
                "id": p.id, "user_id": self.user_id, "conversation_id": self.conversation_id,
                "content": p.offered.image.data, "content_type": p.offered.image.mime,
                "width": p.offered.image.width, "height": p.offered.image.height,
                "kind": p.offered.kind, "caption": p.offered.caption, "alt": p.offered.alt,
                "page_url": p.offered.page_url, "page_title": p.offered.page_title,
                "image_url": p.offered.image_url,
            } for p in placed])
        except Exception:  # noqa: BLE001 - the reply still goes out, without pictures
            logger.exception("Could not save chat images")
            return False
        return True


async def place_reply_images(reply: str, shelf: ImageShelf | None) -> Placement:
    """What the turn does with the model's text: resolve tags, save the images, and fall back
    to a reply with no images when there is no shelf or saving failed."""
    if shelf is None:
        text, stripped = strip_model_images(reply)
        text, tags = _ANY_TAG.subn("", text)
        changed = stripped or tags
        return Placement(text=_tidy(text) if changed else reply,
                         removed=[f"{stripped + tags} image reference(s); images are off for this turn"] if changed else [])
    placement = shelf.place(reply)
    if placement.placed and not await shelf.save(placement.placed):
        text = _PLACED.sub("", placement.text)
        return Placement(text=_tidy(text), removed=[*placement.removed, "all images: they could not be saved"])
    return placement
