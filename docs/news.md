# News

A personal news feed: the backend reads a fixed list of RSS and Atom feeds, drops
duplicates, has a model label each story, and serves the ones that are not politics or rage bait,
newest first. The News tab shows them.

## The tab

`frontend/src/components/news/`, with its state in `stores/newsStore.ts`. Stories are grouped by the
day they came out, for one topic or all. A headline opens the original in a new browser tab. **Save**
puts a story in the sidebar, where it stays; **Hide** takes it out of the feed. Hiding a story
and letting go of a saved one offer an undo. It brings back every story hidden since the notice
appeared; a hidden story has no other way back.

- While the server is still collecting or checking, the tab asks again every 3 seconds, and says so
  when three answers in a row fail. Stories that
  arrive while someone is reading wait behind a "Show new stories" button, so the page does not jump.
- The line above the stories says how many sources failed and opens into the list with each reason.
- An empty feed says which kind of empty it is: still collecting, waiting for a check and why (no key,
  no credits), every source failing, reading turned off, or really nothing to show.

## Sources

The list is `SOURCES` in `domain/news/sources.py`, and that file is the only place to change it.
Delete an entry and its stories stop being shown; add one and it is read the next time
someone opens the feed. Each source has a usual topic: `science`, `technology`, `ai`, `good_news`,
`funny` or `houston`.

The list is the first thing that keeps politics out: no general news outlets and no social media.
The filter below catches the stories a listed site publishes all the same.

**Houston** is a place, not a subject. Every story from a Houston source is served under Houston, and only
those, whatever topic the model gave (`placed` in `domain/news/filter.py`), so local food and events do not
fill Good news. They are in All too. The sources cover weather, food, events, space and local business.
The newspaper, the TV stations and public radio are left out, because they carry crime and city politics. A story that
NASA's main feed and Johnson Space Center's both carry is kept once, under whichever was read first.

Read live on 2026-12-29: 12 of the 13. The Daily WTF's feed redirects to feeds.feedburner.com,
which the test machine could not reach. That machine needs a proxy, so the run used a plain HTTP
client in place of the guarded one; the first run on a normal network is still to be checked. Positive News and Improbable Research were left out
because both answer automated readers with a browser check, which this app does not work around.
All five Houston sources were read the same way that day. Houston Food Finder was left out: it has turned its feed off.

## Routes

All need a signed-in user. Stories are public, so everyone gets the same ones, less those they hid.

| Route | Returns |
|---|---|
| `GET /api/v1/news?topic=&limit=&offset=` | `stories`, newest first, and `refreshing`: true means newer ones are being collected or checked, so ask again in a few seconds. `unchecked` counts stories held back without a label, `check_problem` says why |
| `GET /api/v1/news/sources` | The sources, when each was last read, and why the last visit failed if it did |
| `GET /api/v1/news/{id}/image` | The story's picture, or 404 |
| `GET /api/v1/news/saved` | What the caller saved, latest first, however old |
| `PUT`, `DELETE /api/v1/news/{id}/saved` | Save a story or let go of it. 404 for a story the filter holds back |
| `PUT`, `DELETE /api/v1/news/{id}/hidden` | Hide a story from the caller's feed or bring it back |

## The filter

A model labels, code decides. The model (`llm/news_agent.py`, wording in `prompts/news.py`) gets the
site, headline and first 500 characters of up to 20 stories and returns for each, from fixed lists:

| Label | Values | Not shown |
|---|---|---|
| topic | the five topics above; this is the topic the story is served under | |
| politics | `none`, `passing` (a government or law is only background), `central` (the story is about politics, policy, regulation or public money) | `central` |
| tone | `uplifting`, `funny`, `neutral`, `serious` (bad news told plainly), `rage_bait` | `rage_bait` |

`domain/news/filter.py` holds the rule. Labels are stored and the rule is applied on every read, so
changing it takes effect at once, for stored stories too. Changing the prompt affects new stories
only. When the model is torn between `passing` and `central` it is told to choose `central`, so
science funding and AI regulation are hidden, also when the news is good.

**A story is hidden until it has a label.** The answer is checked in code: values outside the lists,
a missing story or one labelled twice are sent back, twice at most. A story that still has no usable
label stays hidden and is tried again after 30 minutes, on the next visit. If a batch fails because of
one story, it is halved until that story is alone. If the model cannot be used at all (no credits,
a rejected key, answers that never fit), checking stops until the next try and `check_problem` says so. Without an API key
no new story is shown. One person's failing key does not hold up a visitor whose key works.

Each story is labelled once, for everyone, on the key of the person whose visit started it, with
`NEWS_LABEL_MODEL` (default: `FALLBACK_MODEL`, the cheaper one). The tokens and cost are in
`turn_traces` with `source = news`. The model has no tools and story text is marked as data, so the
most a story can do is argue for its own label.

**See the line and move it.** This labels test headlines with the real model and prints each label
with its reason:

```
python -m agent_system.evals news-labels
```

The headlines are in `evals/news_fixtures/headlines.yaml`. Change `expect` where you disagree, then
the wording or the rule until they match. The real model got 23 of 23 on
2026-12-29, before Houston was added. The Houston headlines and the reworded prompt have not been run with it yet.

## When feeds are read

The app has no scheduler. Opening the feed starts a background refresh of the sources last read
more than `NEWS_REFRESH_HOURS` ago (default 3; `0` turns reading off), or 30 minutes ago if that
visit failed. Stored stories are returned without waiting. Only a request that would come back
empty waits, for at most 5 seconds. Each feed's stories are stored and sent to be labelled as soon as it answers,
so a slow site holds up nobody else.

Fetching uses the same rules as the page reader: public addresses only, robots.txt honoured, an
honest User-Agent. From each feed the newest 30 entries of the last 30 days are taken. Stories
older than 30 days are deleted at the next refresh, with their pictures and labels, and so are the stories of
a source taken off the list. A story somebody saved is kept until nobody has it saved, also when its
source or the filter's rule changes.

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

Five tables, created at startup (`persistence/news_models.py`): `news_stories`, `news_labels`,
`news_images`, `news_feeds` (each source's last visit) and `news_marks` (who saved or hid what).

## Tests

`tests/unit/news/` covers the feed formats, unsafe input, duplicates, timing, and the labeller
with a scripted model.
`tests/e2e/api/test_news_api.py` runs the routes with the web replaced at the HTTP client
and the model by a function.
