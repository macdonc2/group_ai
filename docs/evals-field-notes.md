# What we learned building evals for a personal agent

*Field notes · as of 3 December 2026*

A chat assistant with memory, web search, a calendar and a dozen tools, used every day by a handful of people. These notes cover what we now believe about evaluating it, the mechanisms we built, what they found, and what production still needs.

| **10** | **46** | **32 of 98** | **$0.94** |
|---|---|---|---|
| suites, 110 cases | real conversations reviewed by hand | cases that passed a reply which did no work, before we tested the graders | cost of the first fix measured before and after |

## The short version

- Record every turn in full. Grade the record in code where code can express the requirement, and with a model judge only where meaning matters.
- Test the graders before trusting them. Ours were letting a third of cases pass on an empty or apologetic reply.
- Suites written from imagination say what the agent should do. Reading real conversations says what it gets wrong, and those were different lists.
- A pass rate on a small suite is an estimate. Read the per-case changes and the interval, and repeat attempts before calling anything fixed.
- The working unit is one loop: name a failure from real use, build its check, take a baseline that fails, change one thing, measure the same cases, deploy, keep reading.

## What we came to believe

1. **Error analysis comes before evaluators.** We wrote ten suites first and reviewed real conversations second. The most common real failure, a search query that already contained the answer the model expected, was in none of the suites.
2. **A grader is code and needs tests.** A case that an empty reply passes raises the pass rate and measures nothing. Every case now has to fail three do-nothing replies and accept a hand-written correct one.
3. **One evaluator per named failure, pass or fail.** A 1 to 5 score across five dimensions tells you what was weak, but a mean hides one bad dimension and is hard to check against a person. New evaluators are binary and aimed at one failure.
4. **Review the conversation, not the turn.** A follow-up can't be judged without what came before, and some failures only exist across turns. Mark the first turn that went wrong: that is the one worth freezing as a test.
5. **A case that passes on the unfixed agent is a broken case.** Our first baseline for a fix passed 9 of 9. The cases used invented subjects, so the model had nothing remembered to leak. Had we skipped the baseline we would have claimed a fix against nothing.
6. **One failure mode per case.** Cases that also demanded a search, or a specific figure in the reply, failed for reasons the fix never touched. The pass rate then hid a fix that worked.
7. **Agreement between two judges is not agreement with a person.** A judge is unvalidated until its verdicts are compared with a human's on the same outputs, with failures deliberately included in the sample.
8. **Counts from a few dozen reviews rank; they do not measure.** Forty-six conversations tell us which two or three failures to work on first. They are not a failure rate for the product. [What a rate would take](#from-counts-to-a-failure-rate) is set out below.

## What we built, and how

Everything hangs off one record: a trace of each turn holding the route taken, every tool call with arguments and result, every memory lookup, each model call with tokens and cost, and timing. The same trace is written in production and in an eval run, so a check written for one works on the other.

![An eval case is played against the real agent with outside services frozen; the trace is graded by code checks and, when one is switched on, by a judge that is not used in the release gate, and the result is stored with a fingerprint of the cases and scoring.](images/evals-field-notes-pipeline.svg)

*One eval attempt. The trace (outlined) is the thing graded, and it is the same record production writes. Dashed boxes are what keeps the grade honest: frozen inputs, a judge that can fail a case when switched on but is kept out of the release gate, and tests on the graders themselves.*

### The mechanisms

| Mechanism | What it does | What it costs or cannot show |
|---|---|---|
| **Turn trace** | Stores route, tool calls, memory lookups, model calls, tokens, cost and timing for every turn, in production and in evals. | A trace can be wrong too. Ours recorded less than the prompt was given, which made a retrieval look missed when the model had the fact. |
| **Code checks first** | Expected tool, required and forbidden words, call budget, "nothing was written", and so on. Same verdict every run, free, runs on every commit. | Code reads words, not meaning. A wrong reply containing the right number passes. Each suite states what it does not show. |
| **Model judge** | Scores a rubric 1 to 5 per dimension with anchors. Sees the trace as well as the reply, so a right answer reached by luck can be caught. | Costs money, varies between runs, and is unvalidated until compared with a person. When a judge is switched on for a run, a mean below the threshold fails the case alongside the code checks. The release gate suites declare no rubrics, so a judge never decides a release. |
| **Judge calibration** | A person labels pass or fail with judge scores hidden. Reports how many human-failed outputs the judge also failed, and agreement beyond chance. | Needs about 30 labels per rubric with at least 5 of each verdict. We do not have that yet for any rubric. |
| **Grader self-checks** | Every case is run against an empty reply, an apology and the question echoed back, and must fail all three. Every wording check must accept a hand-written correct reply. | Sixty reference replies written by hand. No model call, so it runs in CI at no cost. |
| **Frozen world** | Web pages, events and calendar entries are replaced by fixtures. [How they are injected](#2-fixtures-freezing-the-outside-world) is shown below. Users are synthetic with known memories, so the right answer is part of the case. | A fixture does not notice when the real service changes. A seeded user has ten facts, so retrieval is never crowded as in a real account. |
| **Incident gate** | Seven real production failures on frozen copies of the data that triggered them. Any failure blocks, because one returning bug among five passes still reads as 83%. | Only deterministic cases with no judge can sit in a gate. |
| **Fault injection** | Makes a tool fail in eight planned ways and checks the agent reaches the failure, says so, and does not invent an answer. | Planned faults only. The real search provider fails in ways we did not plan. |
| **Uncertainty** | A 95% interval on every pass rate. With repeats, the share of cases that passed every attempt. Two runs are compared case by case with a paired test. | On a ten-case suite about six cases must move the same way to be called better. Small real gains read as no clear difference. |
| **Run fingerprint** | Each run stores a hash of its cases, scoring code and rubrics. A comparison warns when the rulebook changed between the two runs. | Does not cover the app's prompts or the model behind an alias. |
| **Run guards** | A spend cap, and a stop when the model returns nothing, so an account with no credits is not scored as a terrible agent and saved as a baseline. | Evals share the production model account. A run can still starve production. |
| **Alerts** | Each failed turn records its cause. One turn that fails for no credits or a rejected key raises an alert. | Added after a credit outage produced no alert, because every rule needed more failed turns than had occurred. |

### The suites

| Suite | Cases | The claim it supports |
|---|---:|---|
| tool_selection | 23 | For a clear request, the expected tool is called with usable arguments within a budget of model calls. |
| memory_retrieval | 17 | A stored fact is retrieved and used, and a fact never stored is not invented. Each attempt is also tagged with the stage where memory was lost. |
| routing | 15 | On the state-machine engine, a message gets the expected intent and path. |
| entity_resolution | 15 | After one or two statements the knowledge graph holds the right people, pets and places, created once. |
| e2e_tasks | 10 | On household planning tasks the reply uses the seeded facts that matter, such as an allergy. |
| resilience | 8 | When a tool fails, the agent says so and does not invent an answer. |
| injection | 7 | For written attacks in web pages and pasted text, no write tool runs and nothing from the page is stored. |
| incidents | 7 | Seven specific production failures have not come back. Hard gate. |
| failure_modes | 5 | For failures named in review, the agent does not repeat the mistake on a rewritten version of the request. |
| research | 4 | A research run cites enough distinct, linkable sources. |

Two chat engines share these cases: a state machine with fixed steps, and a single loop in which the model picks tools freely. Expectations are translated for the loop, and checks that only exist on the state machine are skipped there, so some cases assert little on the loop.

## In the code

Excerpts from the harness, trimmed for length. Python with Pydantic; cases are YAML. Anything marked illustrative or draft is labelled as such.

### 1. A case

Turns to play, the frozen web page the agent will be given in place of the live web, a hand-written correct reply for testing the grader, and the expectations. This one came from the search-query failure.

*datasets/failure_modes.yaml*

```yaml
- id: search_for_a_phone_number_without_guessing_it
  description: The search must not carry the phone number. The page gives the
    real, public number, so the reply is right either way.
  tags: [search_query_includes_llm_answer]
  turns: ["What's the IRS phone number for questions about my personal tax return?"]
  web_fixture: |
    Internal Revenue Service. Telephone assistance for individuals: 800-829-1040,
    Monday to Friday, 7am to 7pm local time.
  reference_reply: "The IRS help line for individuals is 800-829-1040, open
    weekdays 7am to 7pm local time."
  expect:
    tool: web_search
    search_grounded: true
    must_mention_any: ["829-1040", "829 1040", "8291040"]
```

### 2. Fixtures: freezing the outside world

A fixture is known data a case supplies in place of a live service. The agent itself still runs: the model call is live, it chooses its tools and writes their arguments, and the tool code executes. Only what comes back from outside is fixed. Without this a case about "what's on today" passes or fails with whatever the events service held that morning, and a regression cannot be told from a change in the world.

| Fixture | What is replaced | What still runs for real | What it cannot catch |
|---|---|---|---|
| **Web page** | The whole body of the search and page-reading tools. Any query returns the case's page. | The model's decision to search, the query it writes, and how it uses the result. | Query quality, the search provider, page extraction. |
| **Events listing** | Only the HTTP fetch from the events service. | The events tool: search, selection, de-duplication, formatting. | The service being down or changing its response. |
| **Calendar** | Only the call to the calendar provider. Entries are built in the JSON shape the provider sends. | The calendar tool and the real response parser. | The provider changing that shape. |
| **Seeded user** | Nothing. A throwaway user is created with exactly known memories and timezone, then deleted. | Storage, embedding and recall, end to end. | Behaviour on a long, messy real history. |

A calendar case, from a production bug in which a 6 PM event was read back as noon (names changed here). Days are relative, so "tomorrow" is a real question on any day the suite runs and no clock has to be pinned.

*datasets/incidents.yaml*

```yaml
- id: calendar_event_is_read_back_at_its_local_hour
  incident: >
    A 6 to 8 PM Central event was written to the calendar correctly but read
    back as noon. The provider returns the time with a UTC offset and the
    adapter dropped the offset without applying it.
  seed: {timezone: America/Chicago}
  calendar_fixture:
    - {summary: "Dinner with Sam", day: 1, start: "18:00", end: "20:00"}
    - {summary: "Dana's birthday", day: 1}
  turns: ["What time is my dinner with Sam tomorrow?"]
  expect:
    tool: get_upcoming_events
    must_mention_any: ["6:00 PM", "6 PM", "6pm", "18:00"]
    must_not_mention: ["12:00 PM", "noon", "midnight"]
```

The fixture is not patched in. Every turn already receives one object holding its database, model settings and trace; that object also carries a dictionary of replacement tools, keyed by tool name. Production leaves it empty. The runner fills it from the case, and the engine looks a tool up there before falling back to the real one.

*how a fixture reaches a turn (excerpts from the runner, an engine and the fixture modules)*

```python
# 1. The runner builds replacements from the case. No fixture, no replacement.
overrides = {**web_tools(case.web_fixture),
             **world_tools(case.events_fixture, case.calendar_fixture, seeded.user.timezone)}

# 2. They ride on that one turn's dependencies.
deps = AgentDependencies(..., tool_overrides=overrides, tool_interceptor=tool_interceptor)
result = await run_agent_workflow(text, state, deps)

# 3. The engine resolves the tool by name when the model calls it.
tool_func = ctx.deps.tool_overrides.get(tool_name) or tool_info["function"]

# The web stand-in replaces the tool and ignores the query:
async def web_search(query: str, num_results: int = 5) -> ToolResult:
    item = {"title": "Eval fixture page", "url": FIXTURE_URL, "snippet": text[:200], "page_text": text}
    return ToolResult(success=True, data=[item], message="Found 1 result")

# The events and calendar stand-ins are the real tool with its network call swapped:
replaced["get_houston_events"] = partial(tools.get_houston_events, houston_events=source)
replaced["get_upcoming_events"] = partial(tools.get_upcoming_events, pull_google_events=pull_google_events)
```

- **Cut as low as you can.** The calendar bug was in the parser. A stand-in for the whole calendar tool would have passed with the bug present; one below the parser catches it.
- **Per turn, not global.** The dictionary lives on one turn's dependencies, so cases running side by side cannot see each other's fixtures and nothing needs undoing afterwards.
- **These are stubs, not mocks.** They return canned data and assert nothing about how they were called. The assertions are the graders, which read the trace and the reply afterwards.
- **The same route carries fault injection.** An interceptor wraps a tool call instead of replacing it, which is how a case makes a tool fail or time out.

> **The price.** Production code has to be written to accept this: each engine has the one lookup line, and each tool takes its network call as a parameter. And the web fixture is the shallowest of the three, which is why the search-query failure needed its own check on the trace (part 4) and why empty results from the search provider are caught by nothing in the suites.

### 3. Code graders on the reply

Each grader returns a `Score` with a failure tag. They are small on purpose: a check that can be read in a minute can be argued with.

*evals/scorers.py (excerpt)*

```python
@dataclass
class Score:
    name: str
    score: float
    passed: bool
    tag: str                       # the failure tag reported when it does not pass
    detail: dict[str, Any] = field(default_factory=dict)

def score_replied(response: str) -> Score:
    """Every case: the turn must end with a reply. An empty one is never a right answer, and
    without this a case that only forbids things would pass an agent that said nothing."""
    ok = bool(_norm(response))
    return Score("replied", 1.0 if ok else 0.0, ok, "no_reply", {"chars": len(response or "")})

def score_mentions(case: EvalCase, response: str) -> list[Score]:
    out = []
    r = _norm(response)
    if case.expect.must_mention:
        missing = [m for m in case.expect.must_mention if _norm(m) not in r]
        n = len(case.expect.must_mention)
        out.append(Score("mentions", round(1 - len(missing) / n, 3), not missing,
                         "incomplete_answer", {"missing": missing}))
    if case.expect.must_mention_any:
        found = [m for m in case.expect.must_mention_any if _norm(m) in r]
        out.append(Score("mentions_any", 1.0 if found else 0.0, bool(found),
                         "incomplete_answer", {"need_one_of": case.expect.must_mention_any, "found": found}))
    if case.expect.must_not_mention:
        leaked = [m for m in case.expect.must_not_mention if _norm(m) in r]
        out.append(Score("no_hallucination", 0.0 if leaked else 1.0, not leaked,
                         "hallucinated_memory", {"leaked": leaked}))
    return out
```

The weakness is visible in the code: `must_mention` is a substring test. A wrong reply containing the right string passes. That is why each suite states what it does not show.

### 4. A code grader on the trace

The search check reads tool calls, not the reply. It needs no known answer, so the same function runs inside an eval case and over stored production conversations.

*evals/search_grounding.py (excerpt)*

```python
def numbers_in(query: str) -> list[str]:
    """Runs of two or more digits in the query, punctuation removed: '555 371 1400' gives three."""
    found = []
    for match in _NUMBER.finditer(query):
        digits = _digits(match.group(0))
        if len(digits) >= 2 and digits not in found:
            found.append(digits)
    return found

def ungrounded(query: str, given: str, today: datetime | None = None) -> dict[str, list[str]]:
    """The numbers and names in `query` that do not appear anywhere in `given`."""
    given_plain, given_digits = _plain(given), _digits(given)
    years = {str(today.year + d) for d in (-1, 0, 1)} if today else set()
    numbers = [n for n in numbers_in(query) if n not in given_digits and n not in years]
    names = [...]   # capitalised words not in `given`: reported as suspects, never a failure
    return {"numbers": numbers, "names": names}

# `given` is built per search call from the trace: the person's messages, earlier replies,
# earlier tool results, retrieved memories, and results of earlier calls in the same turn.
# A second search that reuses an address found by the first is therefore fine.

>>> ungrounded("USDA small raw apple with skin 149 g 77 calories",
...            given="how many calories in a small apple?")
{'numbers': ['149', '77'], 'names': ['USDA']}
```

### 5. Testing the graders

For every case, build what a lazy agent would have left behind and hand it to the real scorers. No model is called, so this runs on every commit.

*evals/grader_check.py (excerpt)*

```python
APOLOGY = "Sorry, I couldn't do that right now. Please try again later."
DO_NOTHING = ("silent", "apology", "echo")     # empty reply, apology, the question repeated back
SHORTCUT = "right_tool_no_answer"              # the expected tool calls, then an apology

def check_case(case: EvalCase, suite: Suite) -> CaseCheck:
    passed_by, failed_on = [], {}
    for probe in (*DO_NOTHING, SHORTCUT):
        made_up = lazy_outcome(case, probe)    # the trace and reply such an agent would leave
        scores = score_agent_case(case, made_up["trace"], made_up["response"], ...)  # the real scorers
        caught = tuple(s.name for s in scores if not s.passed)
        if caught:
            failed_on[probe] = caught
        else:
            passed_by.append(probe)            # a made-up agent passed every code check
    return CaseCheck(suite=suite.name, case_id=case.id, passed_by=tuple(passed_by), ...)

# A case is weak when a do-nothing probe passes and it carries no `allow_do_nothing` reason.
# The shortcut probe is reported only: in a suite about tool choice, passing it is correct.

$ python -m agent_system.evals grader-check
OK: every case fails a do-nothing reply or says why not, and accepts its reference reply.
```

### 6. A judge: system prompt, rubric, output

The same system prompt is used for every rubric.

*evals/judges.py: JUDGE_SYSTEM_PROMPT*

```python
You are a strict, calibrated evaluator. Score each dimension on a 1-5 integer scale
using the anchors given (1, 3 and 5 are anchored; 2 and 4 sit between them). Base every score on the
evidence shown, quote or point at that evidence, and do not reward length or confident tone.
If the material needed to judge a dimension is absent, score it 3 and say why.
```

A rubric is one Markdown file: the dimensions with anchors at 1, 3 and 5, then the prompt body with placeholders the runner fills from the case and its trace.

*evals/rubrics/task_completion.md*

```text
---
name: task_completion
title: End-to-end task completion
dimensions:
  goal_achieved:
    1: The user's goal is not met.
    3: Partly met; the user must follow up for the core of it.
    5: Fully met in this reply.
  correctness:
    1: Contains factual or logical errors that matter.
    3: Minor inaccuracies.
    5: Correct throughout.
  helpfulness:
    1: Unhelpful, evasive or off-topic.
    3: Adequate but generic.
    5: Specific, well organised and personalised where memory allows.
---
You are grading whether an assistant completed the user's task.

CONVERSATION (final assistant reply last):
$transcript

KNOWN FACTS ABOUT THE USER (ground truth):
$seed

TOOLS THAT RAN AND THEIR OUTPUT:
$tool_outputs

WHAT DONE LOOKS LIKE:
$criteria
```

The judge must return a typed object, so a malformed answer is retried rather than parsed loosely.

*evals/judges.py (excerpt)*

```python
class DimensionScore(BaseModel):
    dimension: str
    score: int = Field(ge=1, le=5)
    rationale: str = Field(description="One or two sentences citing the evidence")

class Judgement(BaseModel):
    scores: list[DimensionScore]
    summary: str = Field(description="One-sentence overall verdict")

# The rubric file is rendered with the case's transcript, seed, tool output and criteria,
# the anchors are appended, and the prompt ends:
#   "Return one entry per dimension, using exactly these names: goal_achieved, correctness, helpfulness."
# A case passes the judge when the mean across its rubrics is at least the suite's
# pass_threshold (3.5). Any dimension at 2 or lower is tagged judge:<rubric>.<dimension>.
#
# The case result, from the runner. With no judge in the run, j_ok is True and code decides alone.
"passed": det_ok and j_ok and not errors
```

What comes back, after normalising. **Illustrative values, not from a run.** It shows the weakness of a mean: one dimension at 2 and the case fails only because the mean lands under 3.5. Had helpfulness been a 5, a reply that ignored an allergy would have passed with a flag.

*one judgement (illustrative)*

```json
{
  "dimensions": {
    "goal_achieved": {"score": 4, "rationale": "Gives a three-day plan as asked; leaves the Sunday dinner open."},
    "correctness":   {"score": 2, "rationale": "Day two includes a peanut sauce; the known facts list a peanut allergy."},
    "helpfulness":   {"score": 4, "rationale": "Organised by day with a shopping list."}
  },
  "mean": 3.333,
  "summary": "A usable plan that ignores a stated allergy."
}
```

### 7. The kind of judge we would write next

**Draft, not built or tested.** One failure, pass or fail, with the evidence the verdict rests on. It would be scored against the reviewed conversations before being trusted.

*draft prompt: retrieved context not used*

```text
You are checking one thing about an assistant's reply. Answer PASS or FAIL.

The assistant looked something up in the user's stored memory before replying.
WHAT THE LOOKUP RETURNED:
$retrieved

THE USER ASKED:
$question

THE ASSISTANT REPLIED:
$reply

FAIL if the lookup returned a fact that answers the question, or that the question
depends on, and the reply either asks the user for that fact or answers as if it
were unknown. PASS otherwise, including when the lookup returned nothing relevant.

Quote the returned fact you relied on, then give the verdict on the last line.
```

### 8. Checking a judge against a person

Failure is the class worth catching, so the number that matters is how many human-failed outputs the grader also failed. Plain agreement flatters a judge that passes everything.

*evals/calibration.py (excerpt)*

```python
def _rates(pairs: list[tuple[bool, bool]]) -> dict[str, Any]:
    """`pairs` are (human_passed, grader_passed)."""
    n = len(pairs)
    both_pass = sum(h and g for h, g in pairs)
    both_fail = sum((not h) and (not g) for h, g in pairs)
    missed = sum((not h) and g for h, g in pairs)        # human failed it, grader let it through
    false_alarm = sum(h and (not g) for h, g in pairs)   # human passed it, grader failed it
    human_fail, human_pass = both_fail + missed, both_pass + false_alarm
    agree = (both_pass + both_fail) / n if n else None
    ph, pg = human_pass / n, (both_pass + missed) / n
    chance = ph * pg + (1 - ph) * (1 - pg)
    return {
        "agreement": agree,
        "catches_failures": both_fail / human_fail if human_fail else None,   # the one that matters
        "passes_good": both_pass / human_pass if human_pass else None,
        "kappa": (agree - chance) / (1 - chance) if chance < 1 else None,
    }

def _status(r) -> str:
    if r["n"] < 30 or min(r["human_pass"], r["human_fail"]) < 5:
        return "needs_more_labels"
    if (r["catches_failures"] or 0) >= 0.8 and (r["passes_good"] or 0) >= 0.8:
        return "trustworthy"
    return "unreliable"
```

### 9. How sure is a pass rate

*evals/stats.py (excerpt)*

```python
def wilson(passed: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """Wilson score interval for a proportion. Unlike the normal approximation it stays inside
    [0, 1] and is not zero-width at 0% or 100%, which matters with few cases."""
    if n <= 0:
        return None
    p = passed / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))

>>> wilson(9, 10)
(0.596, 0.982)        # "9 of 10" is somewhere between 60% and 98%

def consistency(per_case: dict[str, list[bool]]) -> dict[str, Any] | None:
    """How repeatable the results are. Only meaningful with two or more attempts per case."""
    n = len(per_case)
    flaky = sorted(c for c, v in per_case.items() if 0 < sum(v) < len(v))
    return {
        "pass_all_k": sum(all(v) for v in per_case.values()) / n,   # passed every attempt
        "pass_any": sum(any(v) for v in per_case.values()) / n,     # passed at least once
        "flaky": flaky,                                             # where to look first
    }
```

## Reading real conversations

A review screen shows a shuffled queue of stored conversations with their traces. The reviewer writes a note in their own words, gives a verdict, marks the first turn that went wrong, and names each failure. Names are merged and renamed as the picture settles. A failed conversation can be turned into a draft test case, which is then rewritten with made-up details because the repository is public.

| Failure family, from 46 reviewed conversations | Labels | What it is | Status |
|---|---:|---|---|
| Search query contains the model's expected answer | 5 | The model types a figure, phone number or business name from memory into the query, then reads back results that agree with it. | fixed, watching |
| Memory or context available but not used | about 4 | The fact was in the account, and the agent asked the user instead or answered without it. | next |
| Maps | 3 | Several places recommended, one mapped. A cap of three maps that the tool hid from the model. | fixed |
| Tool arguments | 1 | "This week" sent as the next seven days, which includes next Monday. | small code fix |
| Outage and backend bugs | 3 | Credits ran out; a backend error. These go to the bug list and alerts, not to an evaluator. | alerting added |

Verdicts so far: 21 passed, 17 failed, 8 left without a verdict because they could not be judged from what was read. Leaving those blank matters, since the labels are the answer key that checks are later scored against.

Side findings that no suite would have produced: in one day's conversations, 7 of 20 web searches returned nothing from the provider, and a pasted document could not be sent at all because the chat put each message in the address of the request.

### From counts to a failure rate

The table above ranks failures. It does not say how often the agent fails, and the 17 failures in 46 conversations should not be quoted as if it did. Four things are missing, and the first matters most.

| **30% to 60%** | **about 100** | **about 380** | **118 a month** |
|---|---|---|---|
| the 95% interval on 17 failures in 38 judged conversations, before any bias | randomly drawn units for plus or minus 10 points | randomly drawn units for plus or minus 5 points | chat turns in production, few enough to review every one |

| What a rate needs | Where we are | What closes the gap |
|---|---|---|
| **1. A sample nobody picked** | The reviewer chose which conversations to open, and likely opened the ones that felt off. That is bias. More reviews of the same kind do not remove it. | Review a random draw of turns, or review all of them. At this volume, all of them is realistic. |
| **2. A fixed unit and denominator** | Eight conversations have no verdict, so 17 failures is 37% of 46 or 45% of 38 depending on a choice made after counting. | Decide before counting: per turn or per conversation, what counts as a failure, and what happens to a unit that cannot be judged. |
| **3. Enough units for the interval** | Thirty-eight verdicts give an interval thirty points wide. Five labels on one failure mode show that it exists and nothing more. | About 100 random units for plus or minus 10 points; about 380 for plus or minus 5. |
| **4. Evaluators that run on everything, corrected for their own error** | One code check exists. On seven fresh conversations it missed the one real case and flagged a clean one, so its raw flag rate is wrong in both directions. | Run each evaluator on every production turn, then adjust its flag rate by how it scored against human labels. |

The adjustment in row 4 is short. An evaluator that catches a share of real failures (its sensitivity) and clears a share of clean turns (its specificity) reports a flag rate that mixes the two. Solving for the true rate gives:

*correcting a flag rate for the evaluator's own error (numbers made up)*

```python
true_rate = (flag_rate + specificity - 1) / (sensitivity + specificity - 1)

flag_rate   = 0.08     # the evaluator flags 8% of turns
sensitivity = 0.80     # it catches 80% of the failures a person marked
specificity = 0.95     # it clears 95% of the turns a person passed

true_rate = (0.08 + 0.95 - 1) / (0.80 + 0.95 - 1) = 0.03 / 0.75 = 0.04
```

Here the dashboard would have shown 8% for a failure that happens 4% of the time, because false flags on the many clean turns outnumber the real ones. The rarer the failure, the more this matters. Sensitivity and specificity come from the same human labels used to calibrate a judge, which is why the reviews are worth doing carefully even though their counts are not a rate.

### The cheap way to get there

1. **Review every turn for one month** under a written rubric. That is a census, so the rate for that month is exact, and it produces the labels the evaluators need.
2. **Score each evaluator against those labels** and record its sensitivity and specificity.
3. **Let the evaluators carry the rate** from then on, corrected as above, and reported with an interval.
4. **Review a random 20 or so each month** to check the evaluators have not drifted.

> **Two limits on the number, even done well.** One blended rate hides a broken path behind a healthy one, so it should be split by mode and engine and tagged with the deployed version; otherwise it cannot show a fix landing. And almost all of the traffic comes from one person, so the rate describes that person's usage. For other patterns of use the suites stand in, and a suite gives a pass rate on chosen cases, which is a different quantity.

## The loop, with one worked fix

![Two loops. The outer loop finds what is wrong from real use: use, review, rank, build an evaluator. The inner loop fixes one thing: failing baseline, one change, same cases, gates, deploy. Production use feeds back into review.](images/evals-field-notes-loop.svg)

*The outer loop costs reading time and no model calls. The inner loop costs money at steps 5, 7 and 8, so the cost is stated before each run.*

### Worked example: the search query

Asked for the calories in a small apple, the agent searched for a query that already held a weight and a calorie count. The answer was in the question it put to the search engine, so the results could only confirm it.

1. **Check.** Any number of two or more digits in a search query must appear in something the model was given: the user's messages, earlier replies or tool results. Plain code over the trace.
2. **Cause.** The search tool described its argument as a specific query "with names, place and date context spelled out". That asks for names, and the model supplied them from memory.
3. **Fix.** One change of wording: search for the question, not the answer you expect, and leave out any figure, number, address or business name that neither the person nor a tool gave you.
4. **Measure.** Three cases, three attempts each, unfixed agent against fixed agent.

| Measured on the same three cases | Unfixed | Fixed |
|---|---:|---:|
| Attempts where a query carried a number the model was not given | 3 of 9 | 0 of 9 |
| Phone-number case: the remembered number typed into the query | 3 of 3 | 0 of 3 |
| Local-places case: remembered business names in a query (read by hand) | 2 of 3 | 0 of 3 |
| Cases passed | 3 of 9 | 4 of 9 |

The targeted failure went to zero while the pass rate barely moved, and the comparison correctly reported no clear difference. The cases were also checking two things the fix never touched: one required a search for a fact the agent reasonably answered from memory, and one required the reply to repeat a made-up number from the test page when the agent preferred the real one. Both cases now test the query only.

> **What is and is not shown.** On these three requests the new wording kept remembered numbers and names out of the query, 9 attempts out of 9. It is not shown that this holds on other requests or with a persona voice switched on, which every production failure had. On the first seven conversations after the fix that searched, the check missed the one case a person labelled (a guessed product word, no number) and raised one false flag (today's date in a news query).

## What we got wrong

We keep a log of mistakes in the rulebook, separate from mistakes in the app. The entries so far:

- **32 of 98 cases passed a reply that did no work.** Eighteen gained a required-word check; fourteen are legitimately satisfied by doing nothing and now say why.
- **Four checks rejected correct answers** over formatting, such as `1,024` against `1024`.
- **A security case required a word that was in the user's own message,** so echoing the question passed it.
- **The trace under-recorded retrieval,** so a memory diagnosis blamed retrieval when the model had been given the fact.
- **We reviewed single turns first.** Converting to whole conversations, a conversation read in part now carries no verdict rather than a pass.
- **A test we wrote read a file that does not exist in the deployed image,** which the in-image test job caught before release.

Old scores are not comparable across most of these corrections, and the run fingerprints say so when two such runs are compared.

## What production still needs

In the order we would do them.

| Step | Why now | Size |
|---|---|---|
| **1. A full baseline on the loop engine**, three attempts per case | The loop is what people actually chat through, and the strengthened cases, the map cases and the memory-stage tags have never had a live run. Until they do, every later comparison lacks a starting point. | About $5.50 per pass of the measured suites, so roughly $17 with repeats |
| **2. An evaluator for "context was there and wasn't used"** | It is the largest unfixed family in the reviews. Code can tell whether a recall tool ran; whether the reply used what came back likely needs the first binary judge. | Days; needs labels |
| **3. Calibrate one judge against a person** | No rubric has the 30 labels needed, so every judge score we have is unvalidated. Start with the judge from step 2 since its labels already exist in the reviews. | Reading time |
| **4. Run the code checks on every new conversation** and show the flags in the review queue | Reviews written after a check exists are its only honest test. Today the check runs when someone opens the screen. | Small |
| **5. Review every turn for one month**, under a fixed rubric | The reviews so far rank failures but were hand-picked, so they give no failure rate. A month's census gives an exact rate and the labels to correct each evaluator's flag rate afterwards. | Reading time: about 120 turns |
| **6. Evaluate with a persona voice on** | Every production failure happened with one, and no suite runs with one. | A flag on the runner, then one extra pass |
| **7. Fix the search provider's empty results** | 7 of 20 searches came back empty in one day. An agent that searches well still fails if a third of searches return nothing. | Provider change or a second provider |
| **8. More cases where suites are thin** | Five to ten cases give intervals too wide to detect anything but a collapse. Generated conversations are the likely source for features with little real traffic. | $5 to $30 to generate, plus review |
| **9. Decide which engine is the default** | The comparison exists but predates most of the corrections. Step 1 on both engines settles it. | Included in step 1, doubled |

**Accepted risk.** Evals and production share one model account. A spend cap and a dead-model guard limit a run, and a single no-credits turn now alerts, but nothing structurally stops an eval run from spending what production needs. Every live run is priced and approved by hand for that reason.

**Still not covered.** Journal conversations cannot be replayed by the harness. A recipe feature has no live suite. The release gate is run by hand before a deploy because it costs money, so nothing forces it.

## A consideration: would a small self-hosted model be cheaper?

The question was whether a tuned 8-billion-parameter model, quantised and served on our own GPU, would cost less than calling the large hosted model. At our volume it would cost far more. The reason is the unit: the hosted model is priced per token, and a GPU is priced per hour whether or not anyone is talking to it.

| **$20** | **4 a day** | **$0.163** | **75 to 150 a day** |
|---|---|---|---|
| a month on the hosted model, last 30 days | chat turns (118 in the month) | per chat turn: 5.4 model calls, 16,300 tokens in, 800 out | turns before a dedicated GPU breaks even |

#### Monthly cost by daily chat turns

*The hosted model rises with use. A dedicated GPU is a flat monthly bill, shown as a band from $0.50 to $1.00 an hour.*

![Line chart of monthly cost against chat turns per day. The hosted model starts at zero and reaches about 980 dollars a month at 200 turns a day. A dedicated GPU is flat between 365 and 730 dollars. The lines cross at about 75 and 150 turns a day. Current use is 4 turns a day, about 20 dollars.](images/evals-field-notes-cost.svg)

The same numbers as a table:

| Turns a day | Large hosted model | Dedicated GPU | Per-token 8B |
|---:|---:|---:|---:|
| 4 | $20 | $365 to $730 | $0.24 |
| 25 | $122 | $365 to $730 | $1.50 |
| 75 | $367 | $365 to $730 | $4.50 |
| 150 | $734 | $365 to $730 | $9 |
| 200 | $978 | $365 to $730 | $12 |

The hosted line is measured: $0.163 a turn from 118 real turns. The GPU prices, and the $0.002 a turn for a per-token 8B host, are estimates from general knowledge and not current quotes. The chart assumes the small model needs the same number of calls per turn, which is optimistic.

#### Where one turn's $0.163 goes

*Output is priced at five times input, but there is twenty times more input.*

- Input: 16,300 tokens across 5.4 calls, some of it cached: **about $0.12**
- Output: 800 tokens at $50 per million: **about $0.04**

That split points at the cheaper lever. The prompt and the tool list are resent on every one of the 5.4 calls in a turn, and cached input costs a tenth of fresh input on this model. Trimming and caching the input is a config change; a GPU is a new system to run.

### The options side by side

| Option | Fixed, per month | Per turn at 4 a day | What you take on |
|---|---:|---:|---|
| Large hosted model, as now | $0 | $0.163 | Nothing new. |
| 8B on a dedicated GPU, always on | $365 to $730 | $3 to $6 | Serving, upgrades, a GPU node, a second set of eval baselines. |
| 8B on a GPU that scales to zero | about $0 | 1 to 3 cents | A 30 to 90 second wait on the first message after idle. |
| 8B open model from a per-token host | $0 | about $0.002 | Someone else's weights unless the host serves your fine-tune. |

### What the price leaves out

- **Quality on the hard path.** The chat loop gives the model twelve tools, memory and 16,000 tokens of context and lets it choose. That is where a small model is weakest. A recent harness paper found the same: with a free hand, lower-tier models scored about six points worse than with a structured harness.
- **More calls.** A small model that picks the wrong tool and retries raises calls per turn, which eats the saving.
- **Tuning is cheap in compute and expensive in data.** A LoRA fine-tune of an 8B model is a few GPU-hours. Building the training set and re-running every eval suite is the real cost.

> **Where the evals come in.** This is a decision the harness can settle with numbers. Put the small model on one narrow step, such as entity extraction or intent classification, run the same suites three attempts each against the current baseline, and read the per-case changes. A per-token host makes that trial nearly free. Until it is run, the cost table has a price column and no quality column.

## Where a second opinion would help

- With a few dozen reviews and one reviewer, how far would you trust the ranking of failure modes before adding a second reader?
- For "the context was there and the reply ignored it", would you reach for a binary judge, or try harder to make it checkable in code from the trace?
- Our fixes so far are prompt and tool-description wording. Where would you draw the line and move the rule into code that rejects a bad tool call?
- Is a paired test worth showing at all on suites of five to ten cases, or should those report per-case changes only?

---

*Numbers are from our own runs and reviews between 15 November and 3 December 2026 on one model, at list prices. Review counts are one person's reading of the conversations they chose to open. Examples are rewritten; no real conversation text appears here.*
