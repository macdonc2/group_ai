# Improving the agent: the loop

This is the working guide: how a problem seen in a real conversation becomes a named failure,
a check, a fix, and a measurement that the fix worked. The reference for every part is
[evals.md](evals.md); this page is the order to do things in.

There are two loops. The outer one finds what is wrong and is driven by real use. The inner
one fixes one thing and proves it.

```
   OUTER: find what is wrong                      INNER: fix one thing
   ┌──────────────────────────┐                   ┌──────────────────────────┐
   │ 1 use the app            │                   │ 5 baseline run (fails)   │
   │ 2 review conversations   │                   │ 6 change one thing       │
   │ 3 rank failure modes     │ ── top mode ───▶  │ 7 same cases, compare    │
   │ 4 build its evaluator    │                   │ 8 gates                  │
   └────────────▲─────────────┘                   │ 9 merge and deploy       │
                │                                 └────────────┬─────────────┘
                └────────── 10 watch production ◀──────────────┘
```

## Outer loop: find what is wrong

**1. Use the app.** Every turn of a chat, journal message, recipe pitch and graph question is
stored with its tool calls, lookups, timing and cost (`turn_traces`). Nothing to do.

**2. Review conversations.** Evals tab, **Review**.
- Read the conversation whole. Write a note in your own words before picking a name.
- Pass or fail. For a failure, press **Went wrong here first** on the first bad turn, and give
  each thing that went wrong a short name: a *failure mode*.
- Name what you saw, not a category. `search_query_includes_llm_answer` can be checked;
  `tool_optimization` cannot.
- Leave a conversation you cannot judge without a verdict. A forced verdict is noise in the
  answer key that checks are later scored against.
- The queue is shuffled so that reading from the top is a fair sample of the period.

**3. Rank.** The Review summary lists failure modes by count. Take the top one. Set aside
anything that is an outage or a backend bug: those go to the bug list and the alerts, not to
an evaluator. With a few dozen reviews the counts rank the top two or three; they are not a
failure rate.

**4. Build its evaluator.** In this order of preference:

| If the failure... | Build | Example |
|---|---|---|
| shows in the trace of any conversation | A code check that runs over stored conversations | `evals/search_grounding.py` |
| shows only when the right answer is known | A regression case with `expect` fields | The `failure_modes` suite |
| needs judgement to see | A pass/fail judge for that one failure, scored against your labels before it is trusted | None yet |

Then add a regression case:
- On the failed conversation press **Draft a regression case**. It gives YAML with the turns up
  to the first bad one, your note, the tools that ran and the engine.
- **Rewrite it.** The repository is public and the draft is your real conversation. Change the
  request, replace names, and use made-up businesses, addresses and numbers.
- Give it a `web_fixture` with a made-up page if it searches, so it never reaches the live web
  and the right answer exists only in that page.
- Fill in the check the draft leaves as TODO: words a right answer contains and the question
  does not.
- Add a `reference_reply` (a correct answer in ordinary wording) and run:

```bash
.venv/bin/python -m agent_system.evals grader-check
```

It must report OK: the case fails an empty reply, an apology and the question repeated back,
and accepts the reference reply. No model, no cost.

## Inner loop: fix one thing

Steps 5, 7 and 8 call the model and cost money. Say the cost before running. One attempt at
one case is roughly $0.03 to $0.20 on the default model.

**Setup for a local run.** A fresh SQLite file and a local Neo4j on port 7687. `--judge none`
runs code checks only; `--no-analysis` skips the model-written failure write-up. Use
`--concurrency 1` on SQLite and pass `--max-cost`.

To run the unfixed agent without switching branches, make a git worktree of `main` and put
its `src` first on `PYTHONPATH`, keeping the repository root as the working directory. The
commit shown on that run is then the working directory's, not the worktree's, so note which
was which.

```bash
export DATABASE_URL=sqlite+aiosqlite:////tmp/evals_loop.db CHAT_ENGINE=loop
```

**5. Baseline.** On `main`, run the suite the new case is in and save the result:

```bash
.venv/bin/python -m agent_system.evals run --suite failure_modes --judge none --no-analysis --repeats 3 --export /tmp/baseline.json
```

**The new case should fail here.** If it passes on the unfixed agent, the case does not
reproduce the failure. Fix the case before touching the agent, or the "fix" will be measured
against nothing.

**6. Change one thing,** on a branch: a line of the prompt, a tool description, or code. One
change per run. Two at once and nobody can say which one worked.

Prefer a change the model cannot ignore. In rising order of strength: an instruction in the
prompt; the tool's own description; a check in code that rejects a bad call and says why
(`show_map` refuses a vague place this way). Start with the cheapest that could work, and
move up if the measurement says it did not hold.

**7. Same cases, compared.** On the branch:

```bash
.venv/bin/python -m agent_system.evals run --suite failure_modes --judge none --no-analysis --repeats 3 --baseline-file /tmp/baseline.json
```

Read, in this order:
- **The comparison's note about the rulebook.** If it says the cases or the scoring changed
  between the two runs, the difference is not about the agent. Re-run the baseline.
- **Improved and worsened cases,** by name. In a suite this small, the per-case list tells
  you more than the pass rate or the p-value.
- **Consistency.** With three attempts, "passed every time" is the number. A case that passes
  once in three is not fixed.

**8. Gates.** A fix must not break what worked.

```bash
.venv/bin/python -m agent_system.evals run --suite incidents --judge none --no-analysis
```

Every case of `incidents` must pass. Before a larger change, also run the suites it could
touch (`tool_selection` for anything about tools). A single pass of every suite was about
$5.50 when last measured.

**9. Merge and deploy.** Branch, pull request, CI, then the deploy steps in
[ci.md](ci.md). Test in the built image before rolling out.

## Closing the loop

**10. Watch production.** The code checks keep running on new conversations, and you keep
reviewing.
- The Review summary's *Automatic check against your labels* shows how a check lines up with
  a failure mode. Conversations reviewed **after** the check was written are its honest test:
  it was fitted to the earlier ones.
- If you pass something the check flags, or fail something it misses, decide which of you is
  right. If the check is wrong, fix it and add a row to *Corrections to cases and graders* in
  [evals.md](evals.md).
- If the failure mode stops turning up in new reviews, the fix held. If it does not, go back
  to step 6 with a stronger kind of change.

## Rules that keep it honest

| Rule | Why |
|---|---|
| One change per run | Otherwise the result cannot be attributed |
| Same cases before and after | Each run stores a fingerprint of its cases and scoring; the comparison warns when they differ |
| Three attempts per case when it matters | The model is not deterministic; one pass can be luck |
| Do not tune the fix on the cases that test it | A fix shaped around five cases passes those five. Fresh conversations are the test |
| Test the grader before the agent | `grader-check` on every commit; a case that a do-nothing reply passes measures nothing |
| A case that passes on the baseline is a broken case | It does not reproduce the failure |
| One failure mode per case | A case that also requires a search, or a particular figure in the reply, fails for reasons the fix was never meant to change, and the pass rate hides a fix that worked |
| Read the queries and replies, not only the pass rate | In a three-case suite the pass rate moved from 3 to 4 of 9 while the targeted failure went from 3 of 9 to none |
| State the cost first | Eval runs have emptied the model account before |
| Nothing private in the repository | It is public; cases are rewritten, never copied |

## Worked example: the search query

1. **Seen.** Asked for the calories in a small apple, the agent searched for
   "USDA small raw apple with skin 149 g 77 calories". The answer was in the query.
2. **Reviewed.** Four conversations were marked `search_query_includes_llm_answer`, the most
   common failure in the first 49 reviews.
3. **Check.** `evals/search_grounding.py`: a number of two or more digits in a search query
   must appear in something the model was given. It flagged all 4, and 1 of the 7 other
   reviewed conversations that searched. It was written after reading those four, so that is a
   fit and not a test.
4. **Cases.** Three in the `failure_modes` suite, each with a made-up page.
5. **Cause.** The search tool described its argument as "a specific search query with names,
   place and date context spelled out". That asks for names, and the model supplied them from
   memory.
6. **Fix.** The description now says to search for the question and not the expected answer,
   and to leave out any figure, phone number, address or business name that neither the
   person nor a tool result gave. The same rule is one line in the agent's instructions.
7. **Baseline, first try: the cases were broken.** Three cases, three attempts each, on the
   unfixed agent: 9 of 9 passed. The cases asked about an invented apple variety and an
   invented water district, so the model had nothing remembered to type into the query. They
   were rewritten around real subjects (a small apple, the IRS help line) and run again.
8. **Before and after** (2026-11-30, `gpt-6-astra`, single-loop engine, code checks only):

   | | Unfixed agent | Fixed agent |
   |---|---|---|
   | Attempts where a search query carried a number the model was not given | 3 of 9 | 0 of 9 |
   | IRS case: the remembered phone number typed into the query | 3 of 3 | 0 of 3 |
   | Local-places case: remembered business names in a query (read by hand; the check does not gate on names) | 2 of 3 | 0 of 3 |
   | Cases passed | 3 of 9 | 4 of 9 |

   The fix did what it was written to do: the queries are clean. The pass rate hardly moved,
   and the comparison rightly said "no clear difference", because the cases also checked two
   things the fix was never meant to change (step 9).
9. **What the run showed about the cases.** The apple case required a search, and the agent
   answered a stable fact from memory two times out of three: a different failure mode, if it
   is one at all. The IRS case required the reply to repeat a made-up number from the test
   page, and the agent gave the real number and said it could not verify the page: correct
   behaviour, failed by the case. Both cases now test the query only, and both corrections are
   in the log. They have not been re-run since.
10. **What is and is not shown.** Shown: on these three requests, the new wording stopped
    numbers and names from memory reaching the query, in 9 attempts out of 9. Not shown: that
    it holds on other requests, with a persona voice switched on (every production failure had
    one), or over time. That is what reviewing new conversations is for. The whole
    measurement, including the wasted first baseline, cost $0.94.

**Lessons from this one, now rules above:** a case that passes on the baseline is a broken
case; a case should test one failure mode; and a test page should not contradict something
well known unless the point is to see which the agent trusts.

## Where things are

| Thing | Where |
|---|---|
| Review screen | Evals tab, Review; `frontend/src/components/evals/Review*.tsx` |
| Reviews | Tables `conversation_reviews`, `trace_reviews`; logic in `evals/trace_review.py` |
| Code checks on conversations | `evals/search_grounding.py` |
| Cases from failure modes | `evals/datasets/failure_modes.yaml` |
| Checks on the cases themselves | `evals/grader_check.py`, `evals/reference_check.py` |
| Run, compare, history | `python -m agent_system.evals run | compare | history` |
| Fingerprints | `evals/provenance.py` |
| Alerts | `GET /health/alerts`; [observability.md](observability.md) |
