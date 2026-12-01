"""Images found on pages the chat agent read, and a safe way to keep a copy of one.

Two jobs, both free of any model:

1. `images_in_html` lists the images a page offers, each with the text the page itself gives
   for it: a `<figcaption>`, or the `alt` text. Nothing here describes an image; an image the
   page says nothing about is only kept when it is the page's declared lead image (`og:image`).
2. `fetch_image` downloads one image through the same public-address guard as page reads,
   checks what it really is by decoding it, and re-encodes it. The copy that comes out is a
   plain PNG or JPEG of bounded size, whatever the site sent.

Figures inside PDFs are not handled here: Deep Research already lifts those with their
captions (`research/source_figures.py`), and `paper_figures` reuses it.
"""

from __future__ import annotations

import asyncio
import io
import logging
import re
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

import httpx

from agent_system.adapters.outbound.web.url_guard import BlockedURL, guarded_client

logger = logging.getLogger(__name__)

ImageKind = Literal["figure", "photo"]

MAX_PER_PAGE = 6               # candidates kept from one page
MAX_CAPTION_CHARS = 300
MIN_CAPTION_CHARS = 12         # shorter than this is a label ("Figure 2"), not a caption
MIN_ALT_CHARS = 5
MAX_DOWNLOAD_BYTES = 4 * 1024 * 1024
MAX_PIXELS = 40_000_000        # refuse to decode anything larger (decompression bombs)
MIN_WIDTH, MIN_HEIGHT = 240, 160
MAX_ASPECT = 3.5               # wider or taller than this is a banner or a rule, not a picture
MAX_STORED_WIDTH = 1280
MAX_STORED_BYTES = 1_500_000
IMAGE_TIMEOUT = httpx.Timeout(8.0, connect=4.0)
USER_AGENT = "agent-system-reader/1.0 (+https://agent.macdonml.com)"

# What the bytes must start with. The Content-Type header is the site's claim; this is the file.
_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "JPEG"), (b"\x89PNG\r\n\x1a\n", "PNG"), (b"GIF87a", "GIF"), (b"GIF89a", "GIF"),
)
_DECORATION = re.compile(
    r"(logo|icon|sprite|avatar|badge|emoji|pixel|spacer|tracking|banner|advert|/ads?/|placeholder|"
    r"gravatar|button|share|social|profile[-_]?pic)", re.IGNORECASE)
_FIGURE_WORDS = re.compile(
    r"\b(fig(?:ure)?\.?\s*\d|chart|diagram|graph|plot|schematic|architecture|benchmark|histogram|"
    r"heatmap|flow ?chart|curve|table \d)", re.IGNORECASE)
_FILE_NAME = re.compile(r"\S+\.[A-Za-z0-9]{2,5}")
# Sites whose pictures are figures from technical work, whatever the markup says.
_TECHNICAL_HOSTS = (
    "arxiv.org", "openreview.net", "aclanthology.org", "nature.com", "science.org", "ieee.org", "acm.org",
    "biorxiv.org", "medrxiv.org", "ncbi.nlm.nih.gov", "sciencedirect.com", "springer.com", "distill.pub",
    "paperswithcode.com", "semanticscholar.org", "plos.org", "pnas.org", "mlr.press", "neurips.cc",
)


@dataclass(frozen=True)
class ImageCandidate:
    """An image a page offers, with only what the page said about it."""

    url: str                 # absolute http(s) address of the image file
    page_url: str            # the page it was found on
    kind: ImageKind          # "figure": from technical work, must have a caption to be shown
    caption: str = ""        # the page's own words: <figcaption>, else alt text
    page_title: str = ""
    lead: bool = False       # the page's declared lead image (og:image)

    def as_dict(self) -> dict[str, Any]:
        return {"url": self.url, "page_url": self.page_url, "kind": self.kind, "caption": self.caption,
                "page_title": self.page_title, "lead": self.lead}


@dataclass(frozen=True)
class FetchedImage:
    """A verified, re-encoded copy of an image."""

    data: bytes
    mime: str                # "image/png" or "image/jpeg", nothing else
    width: int
    height: int


def _one_line(text: Any, limit: int = MAX_CAPTION_CHARS) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def is_technical_host(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in _TECHNICAL_HOSTS)


def _usable_url(src: Any, page_url: str) -> str | None:
    src = str(src or "").strip()
    if not src or src.startswith(("data:", "blob:", "javascript:")):
        return None
    url = urljoin(page_url, src)
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    path = parts.path.lower()
    if path.endswith((".svg", ".ico")) or _DECORATION.search(path):
        return None
    return url


def _source_of(img: Any) -> str:
    """The best address an <img> gives: the largest srcset entry, else src or a lazy-loading attribute."""
    best, best_size = "", 0.0
    for entry in str(img.get("srcset") or img.get("data-srcset") or "").split(","):
        parts = entry.split()
        if not parts or parts[0].startswith("data:"):
            continue
        try:
            size = float(parts[1][:-1]) * (1000 if parts[1].endswith("x") else 1) if len(parts) > 1 else 1.0
        except ValueError:
            size = 1.0
        if size > best_size:
            best, best_size = parts[0], size
    if best:
        return best
    for attr in ("src", "data-src", "data-original", "data-lazy-src"):
        value = str(img.get(attr) or "").strip()
        if value and not value.startswith("data:"):
            return value
    return ""


def _too_small(img: Any) -> bool:
    """True when the markup itself says the image is tiny. Unknown size is not small."""
    try:
        width, height = int(str(img.get("width") or 0)), int(str(img.get("height") or 0))
    except ValueError:
        return False
    return (0 < width < MIN_WIDTH) or (0 < height < MIN_HEIGHT)


def images_in_html(html: str, page_url: str, limit: int = MAX_PER_PAGE) -> list[ImageCandidate]:
    """Images in a page's main content, with the page's own caption or alt text for each.

    Kept: images inside `<figure>` (caption from `<figcaption>`, else alt), other content images
    that have alt text, and the page's `og:image`. A technical figure with no caption is dropped
    here, so it can never be offered. Never raises; a page that cannot be parsed has no images.
    """
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(html or "", "html.parser")
    except Exception:  # noqa: BLE001 - a page that cannot be parsed just has no images
        return []
    title = _one_line(soup.title.get_text() if soup.title else "", 200)
    technical_site = is_technical_host(page_url)
    found: dict[str, ImageCandidate] = {}

    def keep(url: str | None, caption: str, in_figure: bool, lead: bool = False) -> None:
        if not url or url in found:
            return
        caption = _one_line(caption)
        if _FILE_NAME.fullmatch(caption):
            caption = ""                   # alt text that is only the file's name says nothing
        technical = technical_site or bool(_FIGURE_WORDS.search(caption)) or bool(_FIGURE_WORDS.search(url))
        if technical or (in_figure and re.match(r"\s*(fig(ure)?\.?|chart|diagram)\b", caption, re.IGNORECASE)):
            if len(caption) < MIN_CAPTION_CHARS:
                return                     # a technical figure nobody captioned explains nothing
            found[url] = ImageCandidate(url, page_url, "figure", caption, title, lead)
        elif lead or len(caption) >= MIN_ALT_CHARS:
            found[url] = ImageCandidate(url, page_url, "photo", caption, title, lead)

    main = soup.find("main") or soup.find("article") or soup.body or soup
    for tag in main.find_all(["nav", "footer", "header", "aside", "form"]):
        tag.decompose()
    for figure in main.find_all("figure"):
        img = figure.find("img")
        if img is None or _too_small(img):
            continue
        caption_tag = figure.find("figcaption")
        caption = caption_tag.get_text(" ", strip=True) if caption_tag else ""
        keep(_usable_url(_source_of(img), page_url), caption or str(img.get("alt") or ""), in_figure=True)
    for img in main.find_all("img"):
        if img.find_parent("figure") is not None or _too_small(img):
            continue
        keep(_usable_url(_source_of(img), page_url), str(img.get("alt") or ""), in_figure=False)

    lead = soup.find("meta", attrs={"property": "og:image"}) or soup.find("meta", attrs={"name": "twitter:image"})
    if lead is not None and not technical_site:
        alt = soup.find("meta", attrs={"property": "og:image:alt"}) or soup.find("meta", attrs={"name": "twitter:image:alt"})
        keep(_usable_url(lead.get("content"), page_url), str(alt.get("content") or "") if alt else "",
             in_figure=False, lead=True)

    ranked = sorted(found.values(), key=lambda c: (c.kind != "figure", not c.caption))   # stable: page order within a group
    return ranked[:limit]


def sniff_format(data: bytes) -> str | None:
    """The image format the bytes really are, from their first bytes; None when not one we accept."""
    for magic, name in _MAGIC:
        if data.startswith(magic):
            return name
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def reencode(data: bytes, *, keep_sharp: bool = False) -> FetchedImage | None:
    """Decode an image and write it out again as a plain PNG or JPEG, or None if it is not acceptable.

    Decoding proves the file is the image it claims to be. Writing it out again drops everything
    that is not pixels: metadata (camera location included), animation, and any bytes appended
    after the image. `keep_sharp` keeps PNG for line art (charts, diagrams), where JPEG blurs text.
    """
    kind = sniff_format(data)
    if kind is None:
        return None
    try:
        from PIL import Image

        Image.MAX_IMAGE_PIXELS = MAX_PIXELS
        with Image.open(io.BytesIO(data), formats=[kind]) as raw:
            width, height = raw.size
            if width * height > MAX_PIXELS or width < MIN_WIDTH or height < MIN_HEIGHT:
                return None
            if max(width / height, height / width) > MAX_ASPECT:
                return None
            raw.seek(0)                                   # first frame of an animation
            has_alpha = raw.mode in ("RGBA", "LA", "PA") or "transparency" in raw.info
            picture = raw.convert("RGBA" if has_alpha else "RGB")
        if picture.width > MAX_STORED_WIDTH:
            ratio = MAX_STORED_WIDTH / picture.width
            picture = picture.resize((MAX_STORED_WIDTH, max(1, round(picture.height * ratio))), Image.LANCZOS)
        if has_alpha:                                     # flatten onto white: readable in both themes
            flat = Image.new("RGB", picture.size, (255, 255, 255))
            flat.paste(picture, mask=picture.getchannel("A"))
            picture = flat
        if keep_sharp and kind in ("PNG", "GIF"):
            out = io.BytesIO()
            picture.save(out, "PNG", optimize=True)
            if out.tell() <= MAX_STORED_BYTES:
                return FetchedImage(out.getvalue(), "image/png", picture.width, picture.height)
        for quality in (85, 70, 55):
            out = io.BytesIO()
            picture.save(out, "JPEG", quality=quality, optimize=True)
            if out.tell() <= MAX_STORED_BYTES:
                return FetchedImage(out.getvalue(), "image/jpeg", picture.width, picture.height)
    except Exception as exc:  # noqa: BLE001 - a file Pillow cannot read is simply not an image we show
        logger.info("image rejected: %s: %s", type(exc).__name__, str(exc)[:120])
    return None


async def fetch_image(url: str, *, keep_sharp: bool = False) -> FetchedImage | None:
    """Download one image and return a verified copy, or None. Never raises.

    Public addresses only (`url_guard`), robots.txt honoured, the body read in pieces so an
    oversized file is dropped at the size limit instead of after it has been read into memory.
    """
    from agent_system.adapters.outbound.web.reader import _allowed

    try:
        async with guarded_client(timeout=IMAGE_TIMEOUT, follow_redirects=True,
                                  headers={"User-Agent": USER_AGENT, "Accept": "image/*"}) as client:
            if not await _allowed(client, url):
                return None
            async with client.stream("GET", url) as response:
                if response.status_code != 200:
                    return None
                if not response.headers.get("content-type", "").lower().startswith("image/"):
                    return None
                if int(response.headers.get("content-length") or 0) > MAX_DOWNLOAD_BYTES:
                    return None
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_DOWNLOAD_BYTES:
                        return None
    except BlockedURL as exc:
        logger.warning("Image fetch refused: %s", exc, extra={"event": "ssrf_blocked"})
        return None
    except Exception as exc:  # noqa: BLE001
        logger.info("image fetch failed %s: %s", url[:200], type(exc).__name__)
        return None
    return await asyncio.to_thread(reencode, bytes(body), keep_sharp=keep_sharp)


@dataclass(frozen=True)
class PaperFigure:
    """A figure lifted from a paper's PDF, with the paper's own caption."""

    image: FetchedImage
    caption: str
    page_url: str
    page_title: str


async def paper_figures(url: str, title: str = "", max_figures: int = 2) -> list[PaperFigure]:
    """Captioned figures from an arXiv paper, using the Deep Research extractor. Never raises.

    The abstract page of a paper has no figures in it; they are in the PDF. A figure the
    extractor could not pair with a caption is left out.
    """
    from agent_system.adapters.outbound.research import source_figures
    from agent_system.domain.entities.research import Source

    pdf_url = source_figures.arxiv_pdf_url(url)
    if not pdf_url:
        return []
    try:
        pdf = await source_figures.download_pdf(pdf_url)
        if not pdf:
            return []
        source = Source(id="chat", lane="academic", title=title or url, url=url)
        lifted = await asyncio.to_thread(source_figures.extract_figures, pdf, source, max_figures)
    except Exception as exc:  # noqa: BLE001
        logger.info("paper figures failed %s: %s", url[:200], type(exc).__name__)
        return []
    out: list[PaperFigure] = []
    for figure in lifted:
        caption = _one_line(figure.caption)
        if len(caption) < MIN_CAPTION_CHARS:
            continue
        copy = await asyncio.to_thread(reencode, figure.png, keep_sharp=True)
        if copy is None:
            continue
        label = f"Figure {figure.number}: " if figure.number else ""
        out.append(PaperFigure(copy, _one_line(label + caption), url, title))
    return out
