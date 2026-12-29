"""When two feed entries are the same story.

1. The same page: the addresses match once tracking parameters, `www.`, the scheme, the
   fragment and a trailing slash are ignored.
2. The same story carried by two sources, as press releases are: the headlines match once
   case and punctuation are ignored. Only between different sources, because one source may
   reuse a headline for a regular column, and only for headlines long enough to be specific.

Two outlets writing their own headline about one event are two stories.
"""

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit

_TRACKING = re.compile(r"^(?:utm_.*|fbclid|gclid|mc_cid|mc_eid)$", re.IGNORECASE)
MIN_TITLE_WORDS = 4


def url_key(url: str) -> str:
    """A fixed-length key that is equal for two addresses of the same page."""
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.")
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k)))
    return hashlib.sha256(f"{host}{parts.path.rstrip('/')}?{query}".encode()).hexdigest()


def title_key(title: str) -> str | None:
    """A key for comparing headlines across sources, or None when the headline is too short to tell."""
    words = re.findall(r"\w+", title.casefold().replace("’", "").replace("'", ""))
    if len(words) < MIN_TITLE_WORDS:
        return None
    return hashlib.sha256(" ".join(words).encode()).hexdigest()
