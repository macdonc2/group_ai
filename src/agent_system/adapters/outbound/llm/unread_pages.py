"""A line under the reply for each web page the agent tried to read and could not.

Put there by code, like map links. A page that blocks automated readers is something the
person can still open; a prompt rule would make the model likely to say so, and this makes
it certain.
"""

import re
from urllib.parse import urlsplit

MAX_NOTICES = 3
_REASON = re.compile(r"Couldn't read \S+: (.+?)(?:\. Ask the user|\.?\s*$)", re.S)


def failure_reason(tool_text: str) -> str:
    """Why the page could not be read, in the tool's own words, or "" if it did not say."""
    found = _REASON.search(str(tool_text or "").replace("</untrusted>", "").strip())
    reason = " ".join(found.group(1).split()) if found else ""
    return reason[:120]


def _host(url: str) -> str:
    return (urlsplit(url).hostname or url).removeprefix("www.")


def with_unread_pages(reply: str, pages: list[tuple[str, str]]) -> str:
    """`reply`, with a line for each `(url, reason)` in `pages` that it does not already link to."""
    lines: list[str] = []
    seen: set[str] = set()
    for url, reason in pages:
        if url in seen or url in reply or not url.startswith(("http://", "https://")):
            continue
        seen.add(url)
        why = f" ({reason})" if reason else ""
        lines.append(f"Couldn't read [{_host(url)}]({url}){why}. Open the link to read it yourself; "
                     "nothing above comes from that page.")
        if len(lines) >= MAX_NOTICES:
            break
    if not lines:
        return reply
    return reply.rstrip() + "\n\n" + "\n\n".join(lines)
