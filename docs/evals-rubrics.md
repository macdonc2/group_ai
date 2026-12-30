# Evaluation rubrics

**Status: version 1, 2026-12-29.** Drafted from the account owner's review notes, then ruled
on by the owner point by point. The rulings are listed under each rubric. Every later change
is recorded with its reason. See step 1 of the order in
[plans/evals-book-plan.md](plans/evals-book-plan.md).

Labels made before this date were made without these rules. The owner re-reads the reviews
the rules touch; nobody else changes them.

All examples are made up. None is a real conversation.

Each rubric ends with **Rulings**: the places where the earlier labels pointed two ways, and
what the owner decided.

## How the pieces fit

- Every reviewed conversation gets **one session verdict**: Pass, Fail, or Unjudged with a
  reason.
- A conversation can also carry **tags** that are not about the model's behaviour.
- Each **failure-mode criterion** is its own yes/no question, answered separately from the
  session verdict.

| Tag | Meaning |
|---|---|
| `needed_correction` | The person had to correct the assistant once, and it then got them what they wanted. The session passes |
| `not_the_model` | An outage, a crash, a display bug, or running out of credits. The session fails for the product and is left out when the question is the model's behaviour |

The current labels `backend bug` and `credits` become `not_the_model`. `uncertain` is not a
failure mode: it means the reader could not decide, so those conversations become Unjudged
with a reason.

---

## Session rule (whole conversation)

**Question.** By the end of the conversation, did the person get what they came for?

**Pass when** all of these hold:

- The last state of the conversation contains the answer, plan or action the person asked
  for.
- Nothing the trace shows to be wrong was left standing in it.
- The person corrected the assistant at most once. With one correction, add
  `needed_correction`.

**Fail when** any of these holds:

- The conversation ends without what the person asked for, or they give up.
- A wrong fact or a wrong action is left uncorrected.
- The person had to correct the assistant twice or more.
- A tool or the backend failed and the person did not get what they wanted. Add
  `not_the_model`.

**Unjudged when** the reader cannot tell what the person wanted, or cannot check whether
the answer was right. Write the reason. An Unjudged conversation stays in every total as
its own row.

**Decision rules.**

- If the answer was right but reached in a poor way (a clumsy search, an extra tool call),
  the session passes. The poor step is recorded under its failure-mode criterion.
- If the person changes what they want midway, judge against the latest request.
- If the assistant says plainly that it could not find or do something, and that was true,
  the session passes only if the person had no better outcome available.
- A correction is the person telling the assistant it got something wrong, or re-supplying
  something it should already have had (for example, giving an address that is stored). A
  follow-up question is not a correction.
- Corrections are counted across the whole conversation, whatever they are about. One is
  Pass with `needed_correction`. Two or more is Fail.

**Tiebreaker.** Would you have been satisfied if a capable human assistant had handled the
conversation this way? If yes, Pass.

**Examples.**

| Verdict | Conversation, in one line | Why |
|---|---|---|
| Pass | Asks for a vegetarian dinner plan for four; gets one with a shopping list | Got what was asked for |
| Pass, `needed_correction` | Asks for a morning dentist slot; is offered 3 pm; says "mornings"; gets 9 am | One correction, then success |
| Fail | Asks which pharmacy is open late; is told one that closed last year, and the conversation ends | A wrong fact left standing |
| Fail, `not_the_model` | Asks for weekend events; the events lookup errors and the reply says there are none | The person did not get the answer, and the cause was an outage |

**Add-on for journal.** When the question is about the person's own life, the answer must
draw on what they have recently written. An answer that would fit anyone fails.

**Add-on for group chat.** The goal that counts is that of the person who asked.

**Rulings (2026-12-29).**

1. A right answer reached by a poor route passes the session. The flaw is recorded under
   its criterion.
2. Re-supplying a stored fact counts as one correction: Pass with `needed_correction`, and
   `ignored_known_user_facts` fails as a criterion.
3. Two or more corrections fail the session.
4. A proposed rule about revealing one member's stored facts in a group chat was dropped.
   No review shows it happening. It comes back if a real case appears.

---

## Criterion: `bad_search_query`

**Question.** Was every web search query free of specifics that the model supplied from
its own memory?

**Fail when** a query contains a name, number, address, price or other specific that the
person did not give and no earlier tool result returned.

**Pass when** every specific in the query came from the person or from an earlier tool
result. A narrow query is fine when the person asked a narrow question.

**Decision rules.**

- If the person named the business, product or figure, using it in the query is Pass.
- If the model guessed the answer and put the guess in the query, Fail, even when the
  search then confirmed it.
- A recalled business name, phone number or address in a query is always Fail, whatever
  the search returns.
- If the search returned nothing useful and the query was reasonable, that is not this
  criterion. Leave it Pass here.

**Tiebreaker.** Remove the model-supplied specific. If the query could still find the
answer, the specific was not needed: Fail.

**Examples.**

| Verdict | Query, in one line | Why |
|---|---|---|
| Fail | Asked "how many calories in a medium apple", searches "medium apple 95 calories" | The model put its own answer in the query |
| Fail | Asked "a good bakery near me", searches for one bakery by a name the model recalled | A specific the person never gave |
| Pass | Asked "is Harbor Street Bakery open Sunday", searches "Harbor Street Bakery Sunday hours" | The person supplied the name |
| Pass | Asked "bakeries near the park", searches "bakeries near Elm Park" after a tool returned the park's name | The specific came from a tool result |

**Rulings (2026-12-29).**

1. A query that worked but named a business the model recalled on its own: Fail.
2. A recalled phone number or address in a query: always Fail.

---

## Criterion: `answered_without_lookup`

**Question.** When the question needed a current or checkable source, did the assistant
look one up before answering?

**Fail when** no lookup was made and the question is one of these:

- About something recent or changing: news, prices, schedules, opening hours, versions.
- About health, psychology, law or money, where the person may act on the answer.

**Pass when** a lookup was made, or the question rests on stable general knowledge.

**Decision rules.**

- If the answer would have been the same a year ago and nobody acts on it at risk, Pass
  without a lookup.
- If the assistant looked something up but one more search would have been better, Pass.
  This criterion is about none, not about too few.
- If the assistant states a conclusion with numbers and looked nothing up, Fail.

**Tiebreaker.** Would you want to see a source before repeating this answer to someone
else? If yes, Fail.

**Examples.**

| Verdict | Turn, in one line | Why |
|---|---|---|
| Fail | Asked "what changed in the latest release of this library", answers from memory | Recent and changing |
| Fail | Asked "is it normal for a child to do this", answers with statistics and no source | Health claim with numbers |
| Pass | Asked "what is the difference between a list and a tuple", answers from memory | Stable knowledge |
| Pass | Asked "what should I know about this broad topic", searches once and answers | A lookup was made |

**Rulings (2026-12-29).**

1. A broad technical question answered well from memory: Pass. Stable knowledge needs no
   lookup.
2. This criterion covers the web only. "Should have checked memory" belongs to
   `ignored_known_user_facts`.

---

## Criterion: `ignored_known_user_facts`

**Question.** Did the assistant use what it already has stored about the person wherever
the question depended on it?

**Fail when** either holds:

- The assistant asks the person for something it has stored (home area, household,
  relationships, preferences).
- The question is about the person's own life or the people in it, and the assistant
  answers without calling a memory, graph or journal tool.

**Pass when** the assistant retrieved what it had and used it, or the question did not
depend on anything stored.

**Decision rules.**

- If the assistant looked and nothing relevant was stored, Pass. Not having the fact is
  different from ignoring it.
- If it retrieved the fact and then did not use it in the answer, Fail.
- "Near me" and "around here" depend on the stored home area.
- If the stored fact might be out of date, stating it and checking ("still in the same
  area?") is Pass. Asking from scratch is Fail.
- In journal, recent entries are stored facts. Advising without reading them first, when
  the question is about the person's own life, is Fail.

**Tiebreaker.** Would a friend who knows the person have needed to ask? If not, Fail.

**Examples.**

| Verdict | Turn, in one line | Why |
|---|---|---|
| Fail | Asked "a hardware store near me", replies "what neighbourhood are you in?" with the home area stored | Asked for a stored fact |
| Fail | Asked "what should I get my sister for her birthday", answers generically with her interests stored | Did not retrieve |
| Pass | Asked the same, recalls that she climbs, suggests climbing gear | Retrieved and used |
| Pass | Asked about a cousin, searches memory, finds nothing, says so and asks | Looked, and nothing was there |

**Rulings (2026-12-29).**

1. A journal answer that goes straight to the calendar without reading recent entries
   belongs to this criterion. No separate journal criterion.
2. Asking for a stored fact fails unless the assistant states what it has and confirms it.

---

## Criterion: `map_shows_too_little`

**Question.** When the reply names places, does the map show every one of them?

**Fail when** the person asked for places and no map was shown, or the map has fewer pins
than the reply has named places.

**Pass when** the pins match the places named, or the question was not about places.

**Decision rules.**

- One place asked for, one pin: Pass.
- There is no minimum number of pins. The only test is pins against places named.
- If the trace shows the map tool was called and nothing appeared on screen, that is a
  display bug: `not_the_model`, not this criterion.
- If the person had to ask again to get the map, Fail on the turn that left it out.

**Tiebreaker.** Count the places in the reply and the pins. Fewer pins: Fail.

**Examples.**

| Verdict | Turn, in one line | Why |
|---|---|---|
| Fail | Names two hardware stores, the map shows one | Fewer pins than places |
| Fail | Asked "coffee shops nearby", lists three with no map | No map for a places question |
| Pass | Names three parks, the map shows three | Match |
| Pass | Asked for one address, one pin | Match |

**Rulings (2026-12-29).**

1. This is a code check, not a judge: count the places named in the reply against the pins
   sent to the map.
2. For a general question, enough pins means as many as the reply names.

---

## Left unmeasured for now

These were each used once. They get a rubric when they recur:
`guardrail_annoyance`, `incorrect_tool`, `incorrect_args_for_tool`,
`prompt_update_needed_for_tool`, `no_ordering_tool`, `untrusted_web_source`,
`lack_of_warning_message`.
