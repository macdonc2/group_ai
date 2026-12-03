# Scam Calls

The **Scam Calls** tab lets you log a scam call. It finds what the caller gave away (numbers,
websites, companies, names, payment methods), looks those up, and drafts the complaints to file
with the FTC, the FCC, your carrier, your state attorney general and, when money was involved,
the FBI's IC3. Nothing is filed automatically: each report is text to paste into the official form.

This page explains how it is built and, for each part, what code decides and what is left to
a model or an outside service.

## The short version

| Part | Who does the work | Model call? | Cost |
|---|---|---|---|
| Numbers, sites, emails in text | Patterns, `domain/scamcalls/entities.py` + `phones.py` | No | — |
| Companies, names, payment methods, "callback" | Model extraction, kept only if the quote checks out, `llm/scam_agent.py` | Yes, one call per call logged | default model |
| Voicemail | OpenAI transcription (`gpt-4o-transcribe`), audio then discarded | Yes | ≈ $0.006/min |
| Carrier and line type | Twilio Lookup v2 `line_type_intelligence` | No | ≈ $0.008 |
| Complaint history | FCC consumer complaint open data (`vakf-fz8e`) | No | free |
| Web mentions | Search engine (`ddgs`); only results showing the exact number or name, never people-search sites; links only | No | free |
| Website | RDAP for the domain (age, registrar, abuse address) and its IP (host, abuse address) | No | free |
| Company | OpenCorporates search + officers of the top two | No | needs a token |
| Reverse phone (people-search) | Trestle Reverse Phone API 3.2, trimmed | No | ≈ $0.07 |
| Reports | Templates filled by code, `domain/scamcalls/reports.py` | No | — |

## Items and where they come from

Every item is a row (`scam_items`) with a `kind` (phone, company, person, website, email,
payment), a `role` and an `origin`:

- **Role** matters for phone numbers. The **caller ID** is what your phone showed. A
  **callback** number is one the caller asked you to call or press a key to reach. Anything
  else is **mentioned**.
- **Origin**: `form` (you typed it), `pattern` (found in the text by a regular expression) or
  `model`. A model item is kept only if `check_quote` passes: the quote it gives must be in the
  text word for word (ignoring case and spacing), and the value must be inside the quote (for
  a number, its digits; for a site, its host). Failed items are listed under the call as "not
  kept", with the reason. They are never stored as items.

Phone numbers are stored as E.164. The pattern reader accepts only phone-shaped digit groups
(`713 555 0142`, `1-713-555-0142`, `7135550142`), so a case number like "4417 2290 31" is not
mistaken for one. The FTC and FCC complaint lines are ignored.

The model also suggests who the caller claimed to be, what they asked for, and whether the call
was live or recorded. Suggestions fill only the fields you left empty, and the UI marks them as
suggestions.

## Lookups

"Look up" runs the basic lookups for one item. None of them names a private individual:

- **Phone**: Twilio line type (if configured), FCC complaint count, date range and call types,
  and web mentions.
- **Website**: domain registration (a domain under 180 days old is flagged), registrar and
  its abuse address, the hosting network and its abuse address, and web mentions.
- **Email**: the same domain lookup unless it is a free-mail provider, and web mentions.
- **Company**: OpenCorporates (companies with that name, their status and active officers), or
  search links when no token is set. A scammer usually *borrows* a real company's name, so a
  match is not an accusation, and the result says so.
- **Names and payment methods** are not looked up; they go into the reports as they are.

Web mentions keep only results whose title or snippet shows the exact number (its ten digits,
however punctuated) or the exact site or name, so pages about a similar number are dropped.
Results from people-search and data-broker sites (`PEOPLE_SEARCH_SITES`: Whitepages, Spokeo,
BeenVerified and about 35 more) are always dropped. Without that, a plain web search on the caller ID
would run a people-search through the back door. The first live try showed exactly that: a
Whitepages page naming a person came back for a 555 number. The list is best-effort; a site not
on it can still appear.

Each result is stored as short lines plus links. A successful result starts ticked **In
reports**; you can untick it.

## People-search (reverse phone)

This is the lookup that can name a private person, so it has its own route
(`POST /scamcalls/items/{id}/people-search`) and its own rules, all enforced on the server:

1. **Never on the caller ID.** Caller ID is trivially faked, and the owner it names is most
   likely another victim (`entities.people_search_allowed`). Only callback and mentioned
   numbers qualify. These are numbers the scammer gave you and has to answer.
2. **Acknowledged.** The request must carry `acknowledge_spoofing: true`. The UI shows the
   warning and a checkbox first.
3. **Capped**: `SCAM_PEOPLE_SEARCHES_PER_DAY` (default 10) per user per 24 hours.
4. **Logged**: every run is written to `scam_people_search_log`, which the app never deletes,
   not even when the call is deleted (`GET /scamcalls/people-search-log`).
5. **Trimmed before storage** (`people.trim_owner`): name, person or business, city and state,
   industry, and the date the number was linked to the owner. Street, postal code, coordinates,
   age range, gender and alternate names are discarded.
6. **Leads, not facts.** Results start *unticked*. A ticked lead appears only in the agency
   reports (FTC, attorney general, IC3), labelled "Unverified reverse-phone lookup". It never
   appears in the FCC, carrier or abuse reports.

## The shared scam list

Scam infrastructure is worth publishing: a callback number, website or email the scammer gave
out is something they control, and listing it warns the next person before they pay. A
person's name is not. So the list holds only what `entities.share_allowed` accepts:

| Shared | Never shared, and why |
|---|---|
| Callback and mentioned numbers | Caller IDs: usually faked with someone else's number |
| Websites | Names: fake, or someone else's |
| Email addresses | Companies: usually the real company being impersonated |
| | Payment text: can contain a real person's name |
| | Reverse-phone results: lookups, never items |

How it works:

- **Share** is a button on an item in your own call (`PUT /scamcalls/items/{id}/share`;
  `DELETE` withdraws). One share per account per value, so the count is a count of accounts.
  Deleting the item or the call withdraws your share; an entry nobody shares any more is removed.
- **Every signed-in account** sees the list (`GET /scamcalls/shared`), and a call that contains
  a listed value says "N other accounts have reported this". That cross-check is what makes a
  repeat callback number stand out.
- **The public page** (`/scam-list`, data from `GET /api/v1/public/scam-list`, no sign-in) shows
  only entries an admin approved (`PUT /scamcalls/shared/{id}/status`). It shows the value, the
  number of accounts and dates, never which account shared it.
- **Hidden** entries vanish from the public page and from non-admins, and stay hidden if anyone
  shares the value again, so a wrongly listed number cannot be re-added by sharing it.

The review step exists because anyone with an account can share a number as a "callback", and
a number published by mistake could be someone's own phone. Check a value (look it up, check its
complaint history) before making it public.

## Reports

`build_reports` writes, from the call's data only:

| Report | When | Notes |
|---|---|---|
| FTC ReportFraud | always | narrative + every item + ticked findings and leads + your notes |
| FCC unwanted calls | always | no leads |
| Carrier (7726) | always | "call", then the caller ID |
| State attorney general | always | same as FTC; link to NAAG's list |
| FBI IC3 | money lost or a payment method named | |
| Registrar/host abuse | per website | send to the abuse addresses the lookup found |

## Data and privacy

- Tables: `scam_calls`, `scam_items`, `scam_lookups`, `scam_people_search_log`, `scam_shared` and
  `scam_shares`, created at startup. Every query on calls, items and lookups is filtered by the
  owner's id; another account's ids return 404. The shared list is the one cross-account table.
- Voicemail audio is sent to OpenAI for transcription and not stored; the transcript is.
- No real call data belongs in this repository (it is public): tests use made-up 555 numbers.
- Lookup links open in a new tab only when you click them. The page never loads anything from
  another site, so the frontend's Content-Security-Policy is unchanged.

## Configuration

| Setting | Default | Effect |
|---|---|---|
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | unset | carrier and line-type lookups |
| `TRESTLE_API_KEY` | unset | reverse-phone lookups (the people-search button) |
| `OPENCORPORATES_API_TOKEN` | unset | company registry lookups; otherwise search links |
| `SCAM_PEOPLE_SEARCHES_PER_DAY` | 10 | 0 turns people-search off |
| `SCAM_EXTRACT_MODEL` | `DEFAULT_MODEL` | model that reads notes and transcripts |
| `SCAM_TRANSCRIBE_MODEL` | `gpt-4o-transcribe` | voicemail transcription |

With none of these set, the tab still works: pattern and model extraction, FCC complaints, web
mentions, RDAP and all the reports.

## Known gaps

- The FTC's Do Not Call complaint API (`api.ftc.gov/v0/dnc-complaints`) returned scrambled
  fields when tried on 2026-12-02, so it is not used. The FCC data set covers the same ground
  with a lag.
- `registered_domain` knows only common second-level suffixes (`co.uk` and similar), not the
  full public-suffix list.
- No live run against Twilio, Trestle or OpenCorporates has been made yet; their parsers follow
  the published response schemas and are covered by tests with recorded shapes only.
- The extraction has no eval suite.

## Tests

`tests/unit/scamcalls` (phones, patterns, quote check, people-search rule, trimming, reports)
and `tests/e2e/api/test_scamcalls_api.py` (two users, every route, the people-search rules,
the log surviving deletion). Every model and network call is replaced with a fake.
