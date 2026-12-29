# News

The backend for a personal news feed: it reads a fixed list of RSS and Atom feeds, drops
duplicates, stores the stories and serves them, newest first. No model is involved.

Not built yet: checking single stories (politics, rage bait) and the News tab.

## Sources

The list is `SOURCES` in `domain/news/sources.py`, and that file is the only place to change it.
Delete an entry and its stories stop being shown; add one and it is read the next time
someone opens the feed. Each source has one topic: `science`, `technology`, `ai`, `good_news`
or `funny`.

The list is what keeps politics out for now: no general news outlets and no social media. A
listed site can still publish a story you would not want.

Read live on 2026-12-29: 12 of the 13. The Daily WTF's feed redirects to feeds.feedburner.com,
which the test machine could not reach. That machine needs a proxy, so the run used a plain HTTP
client in place of the guarded one; the first run on a normal network is still to be checked. Positive News and Improbable Research were left out
because both answer automated readers with a browser check, which this app does not work around.

## Routes

All need a signed-in user. Stories are public, so everyone sees the same ones.

| Route | Returns |
|---|---|
| `GET /api/v1/news?topic=&limit=&offset=` | `stories`, newest first, and `refreshing`: true means newer ones are being collected, so ask again in a few seconds |
| `GET /api/v1/news/sources` | The sources, when each was last read, and why the last visit failed if it did |
| `GET /api/v1/news/{id}/image` | The story's picture, or 404 |

## When feeds are read

The app has no scheduler. Opening the feed starts a background refresh of the sources last read
more than `NEWS_REFRESH_HOURS` ago (default 3; `0` turns reading off), or 30 minutes ago if that
visit failed. Stored stories are returned without waiting. Only a request that would come back
empty waits, for at most 5 seconds. Each feed's stories are stored as soon as it answers, so a slow
site holds up nobody else.

Fetching uses the same rules as the page reader: public addresses only, robots.txt honoured, an
honest User-Agent. From each feed the newest 30 entries of the last 30 days are taken. Stories
older than 30 days are deleted at the next refresh, with their pictures, and so are the stories of
a source taken off the list.

## Duplicates

`domain/news/dedupe.py` decides. Two entries are one story when they link to the same page
(ignoring tracking parameters, `www.` and the like), or when two different sources carry the
same headline within 14 days. Two outlets writing their own headline about one event are kept
as two stories.

## Pictures

The frontend only shows images from this app (`img-src 'self' data: blob:`). The first request
for a story's picture downloads it, checks and re-encodes it (`web/page_images.py`), stores it
and serves our copy. Pictures smaller than 240×160 are refused there. The original address
stays on the server.

## Data

Three new tables, created at startup (`persistence/news_models.py`): `news_stories`,
`news_images` and `news_feeds` (each source's last visit).

## Tests

`tests/unit/news/` covers the feed formats, unsafe input, duplicates and timing.
`tests/e2e/api/test_news_api.py` runs the routes with the web replaced at the HTTP client.
