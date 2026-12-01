"""Images a page offers, and the checks a downloaded image must pass. No network, made-up pages."""

import io

import httpx
import pytest
from PIL import Image

from agent_system.adapters.outbound.web import page_images as pi

pytestmark = pytest.mark.unit

PAGE = "https://blog.example.org/posts/caching"


def picture(width=800, height=500, fmt="PNG", mode="RGB", **save) -> bytes:
    out = io.BytesIO()
    Image.new(mode, (width, height), (30, 120, 200) if mode == "RGB" else (30, 120, 200, 128)).save(out, fmt, **save)
    return out.getvalue()


# ---------------------------------------------------------------------------
# what a page offers
# ---------------------------------------------------------------------------

def test_a_figure_takes_its_caption_from_the_figcaption_and_a_photo_from_alt_text():
    html = """<html><head><title>Caching notes</title></head><body><article>
      <figure><img src="/img/latency.png" alt="plot"><figcaption>Figure 2: Median latency by cache size.</figcaption></figure>
      <img src="team.jpg" alt="The team at the spring offsite">
    </article></body></html>"""
    found = pi.images_in_html(html, PAGE)
    assert [(c.kind, c.caption, c.url) for c in found] == [
        ("figure", "Figure 2: Median latency by cache size.", "https://blog.example.org/img/latency.png"),
        ("photo", "The team at the spring offsite", "https://blog.example.org/posts/team.jpg"),
    ]
    assert all(c.page_url == PAGE and c.page_title == "Caching notes" for c in found)


def test_a_technical_figure_with_no_caption_is_not_offered():
    html = """<article>
      <figure><img src="/img/architecture-diagram.png"></figure>
      <img src="/img/benchmark-chart.png" alt="chart">
    </article>"""
    assert pi.images_in_html(html, PAGE) == []


def test_every_picture_on_a_paper_site_counts_as_a_technical_figure():
    html = '<main><img src="/x/overview.png" alt="Overview of the two-stage training pipeline"><img src="/x/a.png" alt="a"></main>'
    found = pi.images_in_html(html, "https://arxiv.org/abs/2401.00001")
    assert [(c.kind, c.caption) for c in found] == [("figure", "Overview of the two-stage training pipeline")]


def test_a_photo_nobody_described_is_kept_only_as_the_pages_lead_image():
    html = """<html><head><meta property="og:image" content="https://cdn.example.org/hero.jpg"></head>
      <body><article><img src="/img/untitled.jpg"></article></body></html>"""
    found = pi.images_in_html(html, PAGE)
    assert [(c.url, c.kind, c.caption, c.lead) for c in found] == [("https://cdn.example.org/hero.jpg", "photo", "", True)]


@pytest.mark.parametrize("tag", [
    '<img src="/static/site-logo.png" alt="Example Org logo">',
    '<img src="/img/drawing.svg" alt="A drawing of a cache">',
    '<img src="data:image/png;base64,AAAA" alt="An inline picture">',
    '<img src="javascript:alert(1)" alt="Not a picture at all">',
    '<img src="/img/thumb.jpg" alt="A small thumbnail" width="80" height="80">',
    '<nav><img src="/img/menu-photo.jpg" alt="A photo in the navigation"></nav>',
    '<img src="ftp://files.example.org/a.jpg" alt="A file on an FTP server">',
])
def test_decoration_and_unusable_addresses_are_dropped(tag):
    assert pi.images_in_html(f"<article>{tag}</article>", PAGE) == []


def test_lazy_loaded_images_and_the_per_page_limit():
    imgs = "".join(f'<img data-src="/img/p{i}.jpg" alt="Photo number {i} of the walk">' for i in range(10))
    found = pi.images_in_html(f"<article>{imgs}</article>", PAGE)
    assert len(found) == pi.MAX_PER_PAGE
    assert found[0].url.endswith("/img/p0.jpg")


def test_the_largest_srcset_entry_is_used_and_a_file_name_is_not_a_description():
    html = """<article>
      <img src="/t/small.jpg" srcset="/t/medium.jpg 1.5x, /t/large.jpg 2x" alt="The lighthouse at dusk">
      <img src="/img/DSC_0042.NEF.jpg" alt="DSC_0042.NEF">
    </article>"""
    found = pi.images_in_html(html, PAGE)
    assert [(c.url, c.caption) for c in found] == [("https://blog.example.org/t/large.jpg", "The lighthouse at dusk")]


def test_a_page_that_cannot_be_parsed_has_no_images():
    assert pi.images_in_html(None, PAGE) == []  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# what a downloaded file must be
# ---------------------------------------------------------------------------

def test_the_format_is_read_from_the_bytes_not_from_what_the_site_says():
    assert pi.sniff_format(picture()) == "PNG"
    assert pi.sniff_format(picture(fmt="JPEG")) == "JPEG"
    assert pi.sniff_format(b"<html><script>alert(1)</script></html>") is None
    assert pi.sniff_format(b"<svg xmlns='http://www.w3.org/2000/svg'/>") is None


def test_an_image_is_written_out_again_as_png_or_jpeg_only():
    photo = pi.reencode(picture(fmt="WEBP"))
    chart = pi.reencode(picture(), keep_sharp=True)
    assert (photo.mime, photo.width, photo.height) == ("image/jpeg", 800, 500)
    assert chart.mime == "image/png"
    assert chart.data.startswith(b"\x89PNG")


def test_rewriting_drops_metadata_and_bytes_hidden_after_the_image():
    exif = Image.Exif()
    exif[0x010E] = "taken at 12 Example Street"
    original = picture(fmt="JPEG", exif=exif) + b"<script>hidden()</script>"
    copy = pi.reencode(original)
    assert b"Example Street" in original
    assert b"Example Street" not in copy.data
    assert b"hidden()" not in copy.data


def test_large_images_are_scaled_down_and_transparency_is_flattened():
    big = pi.reencode(picture(3000, 1500))
    assert (big.width, big.height) == (pi.MAX_STORED_WIDTH, 640)
    flat = pi.reencode(picture(mode="RGBA"), keep_sharp=True)
    assert Image.open(io.BytesIO(flat.data)).mode == "RGB"


@pytest.mark.parametrize("data", [
    picture(100, 100),                     # an icon
    picture(2000, 200),                    # a banner
    b"\x89PNG\r\n\x1a\n" + b"not really",  # the right first bytes, nothing behind them
    b"GIF89a<script>",
    b"",
])
def test_files_that_are_not_a_usable_picture_are_refused(data):
    assert pi.reencode(data) is None


def _client(handler):
    def make(**kwargs):
        kwargs.pop("transport", None)
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)
    return make


@pytest.fixture
def no_robots(monkeypatch):
    from agent_system.adapters.outbound.web import reader

    async def allowed(client, url):
        return True

    monkeypatch.setattr(reader, "_allowed", allowed)


async def test_fetch_returns_a_checked_copy(monkeypatch, no_robots):
    monkeypatch.setattr(pi, "guarded_client", _client(
        lambda request: httpx.Response(200, content=picture(fmt="JPEG"), headers={"content-type": "image/jpeg"})))
    copy = await pi.fetch_image("https://cdn.example.org/a.jpg")
    assert copy is not None
    assert copy.mime == "image/jpeg"


@pytest.mark.parametrize("response", [
    httpx.Response(200, content=picture(), headers={"content-type": "text/html"}),          # not declared an image
    httpx.Response(200, content=b"<html>login</html>", headers={"content-type": "image/png"}),  # declared, but is not
    httpx.Response(404, content=picture(), headers={"content-type": "image/png"}),
    httpx.Response(200, content=b"\x89PNG\r\n\x1a\n" + b"0" * (pi.MAX_DOWNLOAD_BYTES + 10),
                   headers={"content-type": "image/png"}),                                   # too big
])
async def test_fetch_refuses_what_fails_a_check(monkeypatch, no_robots, response):
    monkeypatch.setattr(pi, "guarded_client", _client(lambda request: response))
    assert await pi.fetch_image("https://cdn.example.org/a.png") is None


async def test_fetch_honours_robots_and_the_public_address_guard(monkeypatch):
    from agent_system.adapters.outbound.web import reader
    from agent_system.adapters.outbound.web.url_guard import BlockedURL

    async def disallowed(client, url):
        return False

    monkeypatch.setattr(reader, "_allowed", disallowed)
    monkeypatch.setattr(pi, "guarded_client", _client(
        lambda request: httpx.Response(200, content=picture(), headers={"content-type": "image/png"})))
    assert await pi.fetch_image("https://cdn.example.org/a.png") is None

    async def blocked(client, url):
        raise BlockedURL("not public")

    monkeypatch.setattr(reader, "_allowed", blocked)
    assert await pi.fetch_image("http://10.0.0.5/a.png") is None


# ---------------------------------------------------------------------------
# figures from a paper's PDF (the Deep Research extractor)
# ---------------------------------------------------------------------------

async def test_paper_figures_reuse_the_research_extractor_and_keep_only_captioned_ones(monkeypatch):
    from agent_system.adapters.outbound.research import source_figures as sf

    seen = {}

    async def download(url):
        seen["pdf"] = url
        return b"%PDF-fake"

    def extract(pdf, source, max_figures):
        make = lambda caption, number: sf.ExtractedFigure(  # noqa: E731
            png=picture(), caption=caption, number=number, page=2, width=800, height=500, source=source)
        return [make("Accuracy against training steps for both optimisers.", 3), make("", None)]

    monkeypatch.setattr(sf, "download_pdf", download)
    monkeypatch.setattr(sf, "extract_figures", extract)
    figures = await pi.paper_figures("https://arxiv.org/abs/2401.00001", "A made-up paper")
    assert seen["pdf"] == "https://arxiv.org/pdf/2401.00001"
    assert [f.caption for f in figures] == ["Figure 3: Accuracy against training steps for both optimisers."]
    assert figures[0].image.mime == "image/png"
    assert figures[0].page_title == "A made-up paper"


async def test_only_arxiv_papers_are_opened_as_pdfs():
    assert await pi.paper_figures("https://blog.example.org/a-post") == []


# ---------------------------------------------------------------------------
# the reader and the tools pass candidates on
# ---------------------------------------------------------------------------

async def test_read_webpage_reports_the_pages_images_without_downloading_any(monkeypatch):
    from agent_system.adapters.outbound import web
    from agent_system.adapters.outbound.llm import tools
    from agent_system.adapters.outbound.web import PageResult

    async def read_page(url, max_chars=6000):
        return PageResult(url, "Some text about caches.", "ok", images=pi.images_in_html(
            '<article><img src="/a.jpg" alt="A rack of cache servers"></article>', url))

    monkeypatch.setattr(web, "read_page", read_page)
    result = await tools.read_webpage(PAGE)
    assert result.data["images"] == [{"url": "https://blog.example.org/a.jpg", "page_url": PAGE, "kind": "photo",
                                      "caption": "A rack of cache servers", "page_title": "", "lead": False}]
