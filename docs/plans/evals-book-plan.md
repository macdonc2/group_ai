# Evals plan from the book

A running plan that turns each chapter of the evals book into work on this app. One section
per chapter. Each section says what the chapter asks for, where the app stands against it,
and what to do, with a done-when for every item. Chapter summaries are in our own words.

The repository is public. Nothing here quotes a real conversation; failure-mode names and
counts are the reader's own labels.

| Chapter | Topic | Status |
|---|---|---|
| 3 | Error analysis | Built: Evals → Review (Read, Note, Group, Count). See [evals.md](../evals.md#reading-real-turns-error-analysis) |
| 4 | Collaborative evaluation | Rubrics written ([evals-rubrics.md](../evals-rubrics.md)); the rest planned below |
| 5 | Automated evaluators: code checks, pass/fail judges, corrected rates | Corrected-rate function built; the rest planned below. It changes three Chapter 4 items (see "What Chapter 5 changes in Chapter 4") |
| 6 | Multi-turn conversations: session first, then turn, then coherence | Session rule, drill-down fields and the length split built; the rest planned below. It overrules two Chapter 5 choices (see "What Chapter 6 changes in Chapter 5") |
| 7 | Retrieval: measure the fetch and the answer apart | Planned below; nothing built. It adds two pull requests beside the month of reviewing (see its "Order") |
| 8 | Tool use | Not read yet |

The whole method on one page, with diagrams, is [evals-playbook.html](evals-playbook.html).
It covers Chapters 3 to 7 and gains a section when Chapter 8 is read.

## Decisions settled (2026-12-29)

Answers from the account owner. They close the "Decisions needed" lists in the chapter
sections below; where a section says otherwise, this table wins.

| Question | Decision | Items it settles |
|---|---|---|
| What the plan is for | Learning the method hands-on: every phase is done properly once on this app | All |
| Labelling time | About 1 hour a week, roughly 15 to 20 conversations | C5-3 |
| Who decides | The account owner alone, checked by a blind re-label of a sample of their own older labels each month. No second reader for now | C4-1, C4-3; C4-8 parked |
| A conversation that recovers after one correction | Pass, with a `needed_correction` tag so recoveries are counted on their own | C6-1 |
| One session rule or several | One core rule, plus one or two extra lines each for journal and group chat | C6-1 |
| When a stored fact is stale | Only when the user contradicts it; the newer statement wins. No expiry by age | C6-6 |
| Budget for live eval runs | About $25 a month. Each run is still quoted and approved first | C5-6, C5-8, C6-3, C6-5, C6-7 |
| Judge model | A different model family from the agent's | C5-9 |
| Getting enough fail examples | Real failures first, kept for the test split. Dev and train are topped up with failures scripted on purpose, marked `induced` | C5-3, C5-4 |
| Bar before a judge is frozen | Catches at least 90% of real failures and passes at least 85% of good conversations | C5-6 |
| The existing 1-to-5 judges | Keep running as a trend line; they stop gating once a pass/fail judge covers the ground | C4-7 |
| When to build | Now. Later chapters (retrieval, tool failures) are expected to add items, not change these | Order |
| How it is delivered | One small pull request per step of the order, each with a note on what the book says and how the code follows it | Order |
| Who writes the rubrics | Drafted from the owner's review notes, then every line edited and approved by the owner before use | C4-2, C6-1 |
| Numbers at deploy time | Report only. Nothing blocks a deploy until a judge has passed its test split | C5-7 |
| Upkeep rhythm | Monthly: three weeks of new labels, one week of re-checks | C5-10 |

## Backlog

| Id | Item | Kind | Size | Needs |
|---|---|---|---|---|
| C4-1 | Write down who decides, and one outside check on that person | Doc | 30 min | A decision |
| C4-2 | A written rubric for each failure mode seen 4 or more times | Reading, then code | 2 to 3 h of reading; small build | C4-1 |
| C4-3 | Blind second pass over a fixed set (drift and self-agreement) | Code | Medium | C4-2 |
| C4-4 | Agreement report: Cohen's kappa per criterion, with the disagreements listed | Code | Small | C4-3 |
| C4-5 | Alignment step: every disagreement ends in a rubric change with a reason | Process, small UI | Small | C4-4 |
| C4-6 | Gold set: frozen labels per criterion, tied to a rubric version | Code | Small | C4-5 |
| C4-7 | Grader calibration card: stop presenting kappa as judge accuracy; show the human ceiling | Code | Small | C4-4 |
| C4-8 | A second reader on a shared, non-private set | Code and people | Medium | A decision |
| C4-9 | Keep model suggestions out of anything agreement is measured on | Code | Small | C4-3 |
| C5-1 | Sort every failure mode: unclear instruction, missing tool, or the model not following a clear instruction | Reading | 1 h | C4-2 rubrics on paper |
| C5-2 | Evaluator map: for each mode that survives, one check that needs no reference and one that uses one | Doc | 1 h | C5-1 |
| C5-3 | Labels at the size a judge needs: per turn, with enough fails | Reading, maybe paid runs | Large | A decision |
| C5-4 | Three-way split of the gold labels, with a leak guard | Code | Small | C4-6 |
| C5-5 | Pass/fail judge format: one criterion, definitions, examples, reason then verdict | Code | Medium | C5-4 |
| C5-6 | Judge development loop on the dev split, with every prompt version kept | Code, paid runs | Medium | C5-5 |
| C5-7 | Corrected rate with an interval, for judges and for the code checks already running | Code | Small | Labels on a test split |
| C5-8 | Judge stability: same trace, several runs, count the flips | Code, paid runs | Small | C5-5 |
| C5-9 | Bias guards: judge from a different model family; padding must not change a verdict | Code | Small | C5-5 |
| C5-10 | Upkeep: a fixed rhythm for fresh labels, re-scoring, and re-checking after a model change | Process | Small | C5-7 |
| C5-11 | Metrics over a set of results (hit in top k, share relevant, sameness) | Now C7-3 | — | — |
| C6-1 | A written pass/fail rule for a whole conversation | Doc | 30 min | — |
| C6-2 | Drill-down on every failed multi-turn review: first bad turn, then the kind of failure | Small UI, reading | Small | C6-1 |
| C6-3 | Isolation: replay a failing turn alone, and replay it from the real conversation up to that point | Code, paid runs | Medium | C6-2 |
| C6-4 | Every rate split by conversation length; record what history the model could not see | Code | Small | — |
| C6-5 | Long conversations in the suites, with a check on any turn | Code, paid runs | Medium | C6-2 |
| C6-6 | Memory across sessions: save, recall, update, expire, as cases spanning three sessions | Code, paid runs | Medium | A decision on expiry |
| C6-7 | Perturbation of passing conversations, and a brittleness number per release | Code, paid runs | Medium | C6-5 |
| C6-8 | Whole-conversation pass/fail judge. Now the first judge to build | Code, paid runs | Medium | C6-1, C5-4, C5-5 |
| C6-9 | Simulated users | Not now | — | — |
| C6-10 | Coherence checks on a turn, only for a defined failure | Code | Small | C6-2 shows a recurring kind |
| C7-1 | Record every retrieved item on the trace, on both engines, and show it in Review. **Built** | Code | Medium | — |
| C7-2 | A retrieval test set for memory: made-up corpus, item ids, hard look-alikes, a second user. **Built; questions unread** | Code, a few cents | Medium | — |
| C7-3 | Ranking measures and a retrieval-only run with no chat model | Code | Small | C7-2 |
| C7-4 | Settle three findings from the code by a failing case, then a fix | Code | Small | C7-3 |
| C7-5 | Stored unit and cut-offs as settings: a small grid per path | Code | Medium | C7-3 |
| C7-6 | Faithfulness as a fifth criterion, then its pass/fail judge | Rubric, labels, later paid runs | Medium | C7-1; C5-5 for the judge |
| C7-7 | The four-way table: retrieval right or wrong against answer right or wrong | Code | Small | C7-3 |
| C7-8 | Context swapping as a debugging command | Code, paid runs | Small | C7-2 |

---

## Chapter 4: Collaborative evaluation practices

### What the chapter says

- **Labels are the foundation.** Failure counts, automated graders and fix decisions all
  inherit whatever noise is in the human labels. People disagree with each other, and one
  person disagrees with themselves on a different day.
- **Criteria drift.** What counts as good changes as the reader sees more examples. Rubrics
  have to be revised, and old labels revisited, as that happens.
- **One decider is often enough.** A single trusted expert whose word is final works when
  their authority is clear, the criteria sit inside their expertise, and the volume is
  manageable. A solo developer is that expert by default, and should check their
  assumptions against real user feedback. One decider stops being enough when the domain is
  too wide for one person, the criteria are contested, or the process has to be shown to be
  rigorous.
- **With several annotators, nine steps.** Assemble the team; draft a rubric per criterion
  (a definition plus pass and fail examples, taken from error analysis); pick a shared set
  of 20 to 50 traces that deliberately includes borderline ones; label independently with
  no discussion; measure agreement per criterion; hold an alignment session on the
  disagreements; revise the rubric; repeat on new examples until agreement holds; freeze
  the rubric and a consensus-labelled gold set.
- **Annotate many criteria in one pass, measure each one separately.** One agreement
  number across all criteria hides which rubric is broken.
- **Percent agreement misleads.** If 90% of traces pass, two people labelling at random
  agree about 82% of the time. Cohen's kappa removes chance:
  kappa = (observed − chance) / (1 − chance). The chapter's example has 85% raw agreement
  and a kappa of 0.48. The skew gets worse as the product improves.
- **What kappa to aim for.** About 0.5 is workable for deciding whether to split or merge
  categories. At least 0.6 before a label set is used to validate a judge. 0.7 or more for
  training data or reporting. On subjective criteria 0.4 is already real progress. Below
  the bar, stop labelling more and read the disagreements.
- **Human agreement is a ceiling for a judge.** A judge cannot be shown to be more
  accurate than the labels it is checked against are consistent.
- **Kappa is for peers, not for checking a judge.** Once gold labels exist, a judge is a
  classifier. Report how often it catches real failures and how often it passes good
  answers, and which way it errs. Kappa only says that two raters differ.
- **Other measures.** Fleiss's kappa for three or more raters. Weighted kappa for ordered
  scales. Krippendorff's alpha when raters do not all label the same items; its bars are
  stricter (0.8 reliable, 0.67 tentative). Prefer pass or fail over 1 to 5 scales until
  there is a specific need for finer grades.
- **Alignment sessions.** Share the scores, list each disputed trace with both labels and
  notes, and use a moderator who did not label. For each dispute ask: what did each person
  think, where in the rubric did the wording allow both readings, and what change would
  make future readers agree. Five minutes a case. The output is a rubric change, never a
  ruling on who was right.
- **Five ways to fix a rubric.** Clarify a vague term. Add the disputed case as an
  example. Add an explicit decision rule. Split a criterion that holds two ideas (agreement
  measured on each half shows which half is the problem). For a truly borderline case,
  write down a tiebreaker.
- **Avoid.** Majority voting as a way to fix a rubric; arguing over past labels; skipping
  the written record of each change and its reason. Escalate a stuck dispute to one person
  whose ruling goes into the rubric.
- **Keep everything.** Gold labels and the decision record are needed later to validate
  judges, to fine-tune, to answer questions about method, and to revise criteria.
- **Pitfalls.** Discussing before labelling (the agreement then measures groupthink);
  starting from a vague rubric; reporting only percent agreement; ignoring drift (relabel a
  small anchor set of 10 to 15 early traces from time to time); two annotators leaning on
  the same model, which measures the model's consistency with itself.
- **Three outputs.** A rubric sharp enough for a new reader to apply cold, a gold-labelled
  set, and the record of edge cases and rulings.

### Where the app stands (production, 2026-12-29)

| Fact | Value |
|---|---|
| Conversation reviews | 67: 31 passed, 28 failed, 8 noted and not judged |
| Single-turn reviews | 21: 18 passed, 3 failed |
| Reviewers | 1 |
| Last review saved | 2026-12-12 |
| Failure-mode names in use | 16 |
| Modes seen 4 or more times | `bad_search_query` 6, `ignored_known_user_facts` 5, `answered_without_lookup` 4, `map_shows_too_little` 4, `uncertain` 4 |
| Modes with a written definition | 4 of 16 |
| Modes with pinned examples | 0 |
| Human labels on eval case results (`eval_human_labels`) | 0, so the grader calibration card has never had data |

Read against the chapter:

| The chapter asks for | The app has | Gap |
|---|---|---|
| A named decider | One reader by design ("a review belongs to one reader") | Never written down as a choice, and no outside check on that reader |
| A rubric per criterion: definition, pass and fail examples, decision rules | `failure_modes.definition` and `examples` (unit ids) | 4 definitions, no examples, no pass rule, no decision rules, no tiebreakers |
| A record of every rubric change and why | Rename and merge on the summary screen | No history. A renamed or redefined mode leaves no trace of the reason |
| Independent labels on a shared set | One review per reader and conversation | A second label on the same unit cannot be stored |
| Agreement per criterion | Weighted kappa between two judges on 1 to 5 scores (`judges.agreement`); kappa between a judge and a person (`calibration.py`) | No human-to-human or self-to-self agreement anywhere |
| Kappa kept away from judge checking | The calibration card leads with "catches failures" and "passes good", which is right, and also shows kappa | Kappa should leave that card, and the human ceiling should arrive |
| A drift check on an anchor set | "Settled after 20 reviews with no new name" | That is a stopping signal, not a drift check. Nothing is ever relabelled |
| Pass or fail labels | Human labels are pass or fail. Model judges score 1 to 5 against a 3.5 cut-off | New judges should be pass or fail per failure mode. Already the stated direction in [evals-field-notes.md](../evals-field-notes.md) |
| A gold set | Reviews, editable in place | Nothing frozen, nothing tied to a rubric version |
| Borderline cases sought out | 8 unjudged conversations and 4 labelled `uncertain` | These 12 are the borderline pool. Today they sit outside the counts |

Two things the app already does that the chapter would endorse: judge scores can be hidden
until the reader has labelled, and the write-up of the search check says plainly that it
was fitted to the same conversations it was scored on.

### What to do

#### C4-1. Write down who decides

Solo, the single-decider model is the right one here: one person's own conversations, a
few dozen reviews, criteria inside that person's knowledge of what they wanted.

- Add a short "Who decides" paragraph to `docs/evals.md` under error analysis: the account
  owner is the decider for their own conversations; rulings are final and go into the
  rubric.
- Pick one outside check, because a solo decider can drift into personal taste. Options,
  cheapest first: ask each other person who uses the app for the last three replies that
  annoyed them; add a thumbs-down on a reply that lands in the review queue; read the
  queue for one other consenting user with them present.

Done when: the paragraph is in the doc and one outside check has been run once.

#### C4-2. A written rubric per failure mode

Start with the four real modes seen four or more times. For each, fill this in before any
code is written. A text file is enough for the first pass.

```
Criterion: <mode name>
Question:  <one yes/no question a stranger could answer from the trace>
Fail when: <what must be true>
Pass when: <what must be true, including the near-miss that is still acceptable>
Examples:  2 fails and 2 passes, rewritten, each one line with the reason
Decision rules: "If <tricky situation>, label <Pass|Fail>."
Tiebreaker: what to do when it is still unclear
```

Things the current labels already suggest:

- `uncertain` is not a failure mode. It means the reader could not decide. Stop counting
  it as one and treat those conversations, plus the 8 unjudged ones, as the borderline
  pool for C4-3.
- `answered_without_lookup` may hold two ideas (should have searched the web; should have
  used memory). That is the chapter's split-the-criterion case. Do not split on a hunch:
  label a round with it whole, and split only if the disagreements fall along that line.
- `guardrail_annoyance` (3) is a values question, not a factual one. Expect low agreement
  and write its tiebreaker early.
- Five names are each used once and all concern tool choice or arguments (`incorrect_tool`,
  `incorrect_args_for_tool`, `tool_call`, `tool_optimization`,
  `prompt_update_needed_for_tool`). Either merge them into one criterion with a rubric or
  leave them unmeasured until they recur. One-off names cannot have agreement measured.

Build, after the rubrics exist on paper:

- New table `failure_mode_rubrics` (a new table, because the app has no migration tool and
  `create_all` will not add columns to `failure_modes`): mode, version, question, fail
  rule, pass rule, decision rules, tiebreaker, pass examples, fail examples.
- New table `rubric_revisions`: mode, from version, to version, what changed, the reason,
  the unit that prompted it, date. Renames and merges on the summary screen write a row
  here too.
- The Review screen shows the rubric beside the chips while labelling.

Done when: the four modes have a rubric at version 1 with two examples each way, and a
rename leaves a revision row.

#### C4-3. A blind second pass

With one reader there is no second annotator, so the measurable thing is whether the
reader agrees with their own earlier labels when applying the rubric cold. That covers the
chapter's drift pitfall and gives a floor on rubric clarity.

- **Anchor set.** Fix 12 to 15 conversations now: a clear pass and a clear fail for each
  of the four modes, and the rest from the borderline pool. Never change it. Relabel it
  after every 50 new reviews, after any rubric revision, and at least monthly.
- **Round.** A larger blind pass for measuring agreement: 30 to 50 units, chosen for one
  or two criteria at a time, including every positive for that mode and the passes that
  look most like it. New units each round, as the chapter requires.
- **Storage.** New table `review_passes`: reader, unit id, round id, verdict, failure
  modes, note, rubric versions in force, date. The original review is left untouched.
- **Blind means blind.** In a round the screen hides the earlier verdict, note, chips,
  first-bad-turn mark, check flags, judge scores and any model suggestion.

Done when: an anchor round can be started from the Review screen and its labels are stored
without altering the originals.

#### C4-4. Agreement report

- `evals/agreement.py`: a plain `cohens_kappa(a, b)` for categorical labels, with the edge
  cases handled (no items; both raters used one label throughout). Unit-tested against the
  chapter's worked table (75, 10, 5, 10 gives observed 0.85, chance 0.71, kappa 0.48).
- One row per criterion: overall pass or fail, then each mode as present or absent. Each
  row shows the count, each pass's positives, observed agreement, chance agreement, kappa
  with a bootstrap interval from `evals/stats.py`, and the Landis and Koch band.
- No kappa is shown when either pass has fewer than 5 positives for that criterion; the
  row says "too few" and lists the disagreements anyway.
- Below the table, every disagreement: the unit, both labels, both notes side by side.
- Available as `python -m agent_system.evals agreement --round <id>`, an API route, and a
  card on the Review summary.

What the numbers can support today: overall pass or fail has 28 fails and 31 passes, so
its kappa can be estimated from a round of 40. No single mode has more than 6 positives,
so per-mode kappa will read "too few" until a round is built around that mode or more
failures of it are reviewed. An anchor set of 12 detects drift by its disagreements, not
by its kappa.

Done when: a round produces the table and the disagreement list, and the unit test passes.

#### C4-5. Alignment, solo

For each disagreement, five minutes, three written answers: what each pass was thinking,
which words in the rubric allowed both readings, and what change would make the next
reader agree. Then make one of the five rubric changes and save it with the reason and the
unit. The earlier label is not "corrected" in this step. If five minutes does not settle
it, flag it and move on; it goes to a tiebreaker.

Small UI: a "Revise rubric" action on a disagreement row that opens the rubric with the
unit attached and requires a reason.

Done when: every disagreement in a round is linked to a revision row or to a flag.

#### C4-6. Gold set

- A criterion is ready when a round on fresh units reaches kappa 0.6 or more with at least
  5 positives in each pass. 0.5 is enough to keep iterating on splits and merges. 0.7 is
  the bar if labels are ever used for fine-tuning.
- Freezing writes rows to a `gold_labels` table: unit, criterion, label, rubric version,
  round, and how it was settled (both passes agreed, or ruled after alignment).
- At freeze time each criterion's gold rows are split into a development part and a
  held-out part. Checks and judges are written against the first and scored on the second.
  This is the fix for the search check having been fitted and scored on the same
  conversations.
- Gold rows live in the database only. They point at private conversations and the
  repository is public.

Done when: one criterion has a frozen, versioned gold set with a held-out part.

#### C4-7. Grader calibration card

- Keep "catches failures" and "passes good" as the headline. Remove kappa from the card's
  status and from the judge-versus-person table.
- Beside each criterion show the human agreement from C4-4 as the ceiling, with the
  sentence that a judge cannot be shown to beat it.
- Leave `judges.agreement` (two judges on a 1 to 5 scale) as it is: that is agreement
  between peers, which is what weighted kappa is for.
- `eval_human_labels` is empty. Do not start filling it yet. Chapter 5 will say what to
  label and against which gold set.

Done when: the card no longer reports kappa for a judge and shows a ceiling where one
exists.

#### C4-8. A second reader (decide first)

Worth doing if a criterion stays contested after two rounds, or to practise the full
workflow before it is needed at work. What it takes here:

- A shared set that is not private: eval-suite case results, or 20 to 50 rewritten
  conversations. Real conversations stay with their owner.
- `eval_human_labels` allows one label per result and rubric. Its uniqueness has to
  include the reader.
- A round that hides every other reader's labels until it is closed.
- Someone who did not label to run the alignment conversation.
- Cohen's kappa still fits (two readers, full overlap). Fleiss's kappa and Krippendorff's
  alpha are not needed until there are three readers or partial overlap.

#### C4-9. Keep models out of the measurement

- In a round, hide the Group pass's suggested clusters and names along with judge scores.
- A model's labels are never a "second annotator" in the agreement report. A model
  compared with a person is a judge check, reported as catch rates.

Done when: a round shows no model-produced label, score or grouping.

### What not to build

- Fleiss's kappa or Krippendorff's alpha, until there are three readers or readers who
  label different items.
- A 1 to 5 scale for human labels.
- Majority voting. It settles a label and teaches nothing about the rubric.
- More reviews of the same kind before the rubrics exist. More labels under an unclear
  rubric add noise, not evidence.

### Order

1. No code: C4-1, the four rubrics from C4-2 on paper, and the anchor set chosen.
2. One pull request: rubric and revision tables, rubric shown on the Review screen.
3. One pull request: blind rounds, `agreement.py`, the report and the disagreement list
   (C4-3, C4-4, C4-9).
4. First anchor round and first 40-unit round on overall pass or fail. Alignment (C4-5).
5. One pull request: gold freeze with the held-out split, and the calibration card change
   (C4-6, C4-7).

### Decisions needed

1. Which outside check on the decider (C4-1).
2. Merge the five one-off tool names into one criterion, or leave them unmeasured.
3. Whether to bring in a second reader, and on which shared set (C4-8).
4. Relabel cadence for the anchor set: every 50 reviews, monthly, or both.
5. Whether the 8 unjudged conversations get a verdict now or stay as borderline anchors.

### Carried into Chapter 5

- The gold set and its held-out part are what a judge is validated against.
- Human agreement per criterion is the ceiling on any judge's measured accuracy.
- A judge is reported by how many real failures it catches and how many good answers it
  passes, never by kappa.
- New judges are pass or fail for one failure mode each, written from that mode's rubric.

---

## Chapter 5: Implementing automated evaluators

Photographed pages 77 to 100. Page 96 was not in the set; it holds the second of two
illustrative plots and nothing the rest depends on.

### What the chapter says

- **Fix the instruction before measuring the model.** A failure has one of two causes. The
  instruction or the tool set was unclear or incomplete, or the instruction was clear and
  the model still got it wrong. The first kind is fixed by editing the prompt or adding the
  missing tool, and an evaluator for it is wasted work. Evaluators are for the second kind.
  Measuring the first kind measures whether the model can guess what was meant.
- **Two kinds of metric per failure mode.** One compares the output with a known-good
  answer (useful while developing and in CI). One checks a property of the output with no
  answer to compare against (it can run on live, unlabelled traffic). Try to design both
  for each mode that matters. Either can include actually running the output: execute the
  query, replay the tool call.
- **One evaluator per failure mode.** Code when the definition is objective: parse it,
  match a pattern, count, run it, check a rule. Code checks are fast, free and give the
  same answer every time. A model judge only when the failure needs interpretation, and
  then a narrow yes/no question works best.
- **Judges have known biases.** Favouring whichever of two answers comes first, favouring
  longer answers, and going easy on output from the same model as the judge. Raw judge
  scores are therefore not trusted until checked.
- **Four parts of a judge prompt.** One well-scoped criterion. Exact definitions of pass
  and fail, taken from the error-analysis descriptions. A few labelled examples, clear
  passes and clear fails. A structured reply: a one or two sentence reason, then the
  verdict. If a graded scale is ever used, it needs an example for every point on it.
- **Three disjoint sets of labelled traces.** A small training set (10 to 20%) that
  prompt examples are drawn from. A development set (40 to 45%) the prompt is tuned
  against and never quotes. A test set (40 to 45%) that is not looked at until the prompt
  is final. Development and test each want 30 to 50 passes and 30 to 50 fails, even if
  real traffic is nowhere near that balance. A model stops improving after roughly one to
  eight examples, so the training set stays small.
- **Where the labels come from.** The efficient route is one trusted expert who settles
  the rubric and labels the whole set, 100 to 200 traces. Agreement between annotators
  then does not have to be measured. The Chapter 4 group process is for when one expert
  is not workable.
- **The tuning loop.** Write a baseline prompt, run it over the development set, compute
  two rates, read the disagreements, change the wording or swap examples, repeat. The two
  rates: of the traces a person passed, the share the judge passed; of the traces a person
  failed, the share the judge failed. These are used, and not precision and recall,
  because they are exactly the two ways a judge can distort a pass rate. Stop when both
  are high enough (above 90% is the example), weighted by which error costs more. Tune by
  hand before reaching for an optimiser: it teaches you the failure mode, and sometimes
  the label is what changes.
- **When tuning stalls.** Use a stronger model, split the criterion into smaller checks,
  or improve the training examples, especially the edge cases. And check that the labels
  came from someone who knows the application.
- **A judge's raw pass rate is biased, and the bias can be removed.** Run the final judge
  on the test set to get its two rates. Run it on new unlabelled traces to get a raw pass
  rate. Then:

  ```
  true rate = (raw rate + fail-catch rate − 1) / (pass-keep rate + fail-catch rate − 1)
  ```

  clipped to between 0 and 1 (Rogan and Gladen, 1978). When the two rates sum to barely
  more than 1 the judge is no better than a coin and the correction must not be used; the
  chapter's code refuses below 0.05.
- **Then say how sure.** Resample the test set with replacement many times, recompute both
  rates and the corrected figure each time, and take the middle 95% as the interval. Both
  rates high gives a tight interval. One low rate shifts the estimate and widens it. Both
  low means fix the judge first.
- **The interval makes the decision.** A corrected 87% with an interval of 81 to 93
  against a bar of 85 is not yet a yes: either the stakes are low enough that 81 would be
  acceptable, or more test labels or a better judge are needed. 85 to 89 is a yes.
- **Optional, for several outputs per input.** At least one correct in the top k; the
  share of the top k that is correct; the share of all correct items found in the top k;
  closeness in meaning to a reference; and average pairwise similarity as a measure of
  sameness, where the choice of which pairs to compare is the whole design.
- **Pitfalls.** No examples in the judge prompt. Several criteria in one verdict. Assuming
  a judge works untested. The same trace in the prompt and in the set it is scored on.
  Never re-checking: traffic drifts, models are updated, criteria move, so keep labelling
  a handful on a regular rhythm and recompute. And a judge is itself random: run it three
  to five times on one trace, and if the verdict flips the criterion needs more detail.

### Where the app stands (production, 2026-12-30)

**A naming trap first.** The book calls a pass the positive class. This app calls a
failure the positive class, because a failure is the thing worth catching. So the same
two numbers carry different names:

| This app (`evals/calibration.py`) | The book | Meaning |
|---|---|---|
| passes good | true positive rate (TPR) | Of what a person passed, the share the grader passed |
| catches failures | true negative rate (TNR) | Of what a person failed, the share the grader failed |

The app's words are kept. Code that implements the correction takes the two rates by
these names, so nobody has to remember which class is "positive".

| Fact | Value |
|---|---|
| Production turns with code checks stored (`turn_checks`), since 2026-11-12 | 206 |
| Turns with at least one flag | 35 |
| Flags: `search_empty`, `tool_failed`, `turn_error`, `search_ungrounded`, `claims_without_lookup` | 15, 11, 7, 6, 1 |
| The other four checks (`asked_known_location`, `one_map_for_options`, `recent_without_lookup`, `page_failure_unreported`) | 0 flags |
| Traced turns in the last 30 days | 111 |
| Model judges | 5 rubrics, 3 to 5 dimensions each, scored 1 to 5, pass at a mean of 3.5 |
| Judge model and agent model | The same by default |
| Human labels that a grader has been scored against | 0 on eval results; 59 judged conversations and 21 judged turns in Review |
| Fails for the most common single mode | 6 |

Read against the chapter:

| The chapter asks for | The app has | Gap |
|---|---|---|
| Fix unclear instructions before building an evaluator | Done by instinct twice: the search-query prompt fix, and the map cap the tool hid from the model | Never done as a step. Each mode has no recorded cause |
| A check that needs no reference, running on live traffic | Nine code checks on every production turn, stored with a denominator | The strongest part. But eight of the nine have never been scored against a label, and four have never fired |
| A check against a reference | Suites: `expect` fields, frozen web pages, seeded memory | In place |
| Running the output | Tool fault injection; cases replay real tools against stand-ins | In place |
| One evaluator per failure mode | Code checks are one each. Judges are not: each rubric scores several qualities | The five rubrics are general quality scores, not failure-mode evaluators |
| A narrow pass/fail judge | A draft prompt in [evals-field-notes.md](../evals-field-notes.md), not built | Nothing built |
| One criterion per verdict | A judge's verdict is the mean over 3 to 5 dimensions, then over rubrics | The chapter's second pitfall, exactly |
| Examples in the judge prompt | Anchor sentences at 1, 3 and 5. No worked examples | The chapter's first pitfall |
| Reason, then verdict | Each dimension returns a score and a rationale | In place |
| A judge that is not the agent's own model | Same model by default; a second judge from another family is optional | The default invites the leniency bias |
| Guard against rewarding length | The judge is told not to | Told, never tested |
| Training, development and test sets | None. C4-6 planned a two-way split | Needs the third part: where prompt examples come from |
| No trace both quoted and scored | No guard. The search check was fitted and scored on the same conversations, and the doc says so | A guard in code |
| The two rates per grader | `calibration.py` reports both, with the cells | In place, with a bar of 0.8 where the chapter's example is 0.9, and no data |
| A corrected rate | The formula is written out in the field notes with made-up numbers | No code, and nothing to feed it |
| An interval on the corrected rate | `stats.py` resamples cases for suite pass rates | Not applied to a grader's own error |
| A re-check rhythm | "Review a random 20 or so each month" is written down | Not happening: the last review was 2026-12-12 |
| A stability check on the judge | Agent consistency across repeats (`stats.consistency`) | Never applied to a judge |

**The constraint that shapes everything below.** The chapter sizes a judge's labels at 30
to 50 passes and 30 to 50 fails in each of two sets, so at least 60 fails for one
criterion. This app has 28 failed conversations across every mode put together, 6 for the
commonest one, and about 110 turns a month. At a 5% failure rate a mode produces five or
six real fails a month. A properly validated judge for one mode is a year of traffic away
if the fails have to occur naturally.

Three ways through, which combine:

1. **Use what needs no judge.** Code checks cost no labels to build, and scoring one takes
   far fewer labels than tuning a prompt, because there is no development loop to leak
   into. Most of this app's recurring modes are visible in the trace.
2. **Label turns, not conversations, and label all of them for a month.** 110 turns is a
   census. It gives exact rates for that month and the labels every evaluator is scored
   against. The field notes already recommend this.
3. **Make fails on purpose for the one judge worth building.** The chapter allows the
   sets to be unbalanced on purpose. Fails can be produced by running rewritten cases with
   the helping instruction removed or the needed tool withheld (the fault-injection
   harness already does the second). These are real model outputs, but easier to spot than
   natural fails, so a judge's fail-catch rate measured on them is an upper bound. Say so
   beside the number. This costs live runs.

And where the sets stay small, the interval says so. That is the honest output: a wide
interval is a finding, not a defect in the method.

### What to do

#### C5-1. Sort every failure mode by cause

For each named mode, one line: was the instruction clear and present, was the tool there
and described, and did the model still get it wrong? Only the third kind gets an
evaluator. A first reading, to be confirmed against the prompt and tool descriptions, not
taken as settled:

| Mode | Seen | Likely cause | Then |
|---|---|---|---|
| `bad_search_query` | 6 | Was unclear instruction; prompt changed | Now a test of the model following it. Code check exists. Score it on fresh labels |
| `ignored_known_user_facts` | 5 | The fact was in the turn and went unused | Model not following. The one judge worth building first |
| `answered_without_lookup` | 4 | Unknown. Does the prompt say when a lookup is required? | Read the prompt first. If it does not say, fix that and wait |
| `map_shows_too_little` | 4 | Tool description hid a limit | Fixed at the tool. Code check exists as a watch. No judge |
| `guardrail_annoyance` | 3 | No written policy for what should be refused | A decision, then a prompt edit. No evaluator until a policy exists |
| Five one-off tool names | 1 each | Unknown | Wait for a recurrence |
| `turn_error`, `tool_failed`, `search_empty` | facts | Not the model's behaviour | Alerts, never a judge |

Add a `cause` field to the rubric from C4-2: `unclear_instruction`, `missing_tool`,
`model_did_not_follow`, `not_the_model`.

Done when: every mode seen three or more times has a cause written down, and each prompt
or tool fix it implies is either made or listed.

#### C5-2. Evaluator map

For each mode that survives C5-1, name both kinds of check before writing either.

| Mode | Needs no reference (runs on live turns) | Uses a reference (runs in a suite) |
|---|---|---|
| `bad_search_query` | `search_ungrounded`: a number in the query the model was not given | `failure_modes` cases with `expect.search_grounded` and a frozen page |
| `ignored_known_user_facts` | Code for the narrow slice (`asked_known_location`); a pass/fail judge for the rest, shown the retrieved facts, the question and the reply | Seeded memory plus a required phrase or tool argument in the reply |
| `answered_without_lookup` | `claims_without_lookup`, `recent_without_lookup` | Cases with `expect.tool` where the right tool is not in doubt |
| `map_shows_too_little` | `one_map_for_options` | A case asserting the number of places mapped |

The rule from the app's own docs holds: code if it can be seen in the trace, a judge only
if it cannot.

Done when: the table is in `docs/evals.md` beside "From a failure mode to an evaluator",
with each cell marked built, scored, or neither.

#### C5-3. Labels at the size a judge needs

- Switch the unit of labelling to the turn for anything an evaluator is scored on. The
  checks run per turn, and a conversation label cannot say which turn a flag was right
  about (the search check was "right" on a different query from the one the reader meant).
- Label every production turn for one calendar month under the C4-2 rubrics: overall
  pass or fail, then each criterion present or absent. About 110 turns.
- For the first judge (`ignored_known_user_facts`), add made-on-purpose fails as described
  above until its sets hold at least 20 fails each. Mark every such row `induced`, and
  report rates with and without them.
- Sizes to aim for per criterion, and what each buys:

| Fails in the test set | What can be said |
|---|---|
| Under 5 | Nothing. Show the cells, no rate |
| 5 to 19 | A rate with a wide interval. Enough to see a broken check, not to trust a good one |
| 20 to 29 | Usable for a low-stakes watch |
| 30 to 50 | The chapter's size |

Done when: one month of turns is labelled and the count of fails per criterion is known.

#### C5-4. Three-way split with a leak guard

Replaces the two-way split in C4-6.

- `gold_labels` gets a `split` column: `train`, `dev`, `test`. Assigned once at freeze
  time, by a hash of the unit id within each label so passes and fails are spread evenly,
  roughly 15 / 40 / 45. Never reassigned. New gold rows are assigned the same way.
- A judge's prompt examples are loaded only through one function that reads `train` rows.
- A unit test and a run-time check: no unit quoted in a judge prompt appears in `dev` or
  `test`. A run that would break this refuses to start.
- Every scoring run against `test` is recorded with the prompt version. A second look at
  `test` after a prompt change is visible, because once that happens the test set has
  become a development set.
- The same discipline applies to code checks: a check written after reading a set of
  turns is scored only on turns reviewed afterwards.

Done when: one criterion's gold rows carry a split and the leak test fails when a dev unit
is put into a prompt.

#### C5-5. Pass/fail judge format

A second judge type beside the 1 to 5 rubrics, which stay as they are for suites and are
described in the docs as general scores that have not been validated.

- Files in `evals/binary_judges/<mode>.md`: front matter with the criterion, the pass and
  fail definitions copied from the rubric at a stated version, and the inputs it needs.
  The body is the prompt. Examples are not in the file: they are filled from `train` rows
  at run time (two to four each way to start; the chapter's ceiling is about eight).
- Output model: `reasoning` (one or two sentences, quoting the evidence) then `answer`
  (`Pass` or `Fail`). Reason first, so the verdict follows it.
- The judge is shown only what the criterion needs. For `ignored_known_user_facts`: what
  the lookup returned, the question, the reply. Not the whole trace.
- Stored per turn beside the code-check flags, with the judge file's hash and the model.
- Each case in a suite can name binary judges the way it names rubrics now.

Done when: one judge file exists, runs on a stored turn, and returns a reason and a
verdict. Not done when it "looks right": that is C5-6.

#### C5-6. Judge development loop

- `python -m agent_system.evals judge-dev --judge <mode>` runs the judge over the `dev`
  split and prints: passes good, catches failures, the four cells, then every false pass
  and false fail with the judge's reason beside the reader's note.
- Each run stores the prompt hash, model, example ids and both rates, so the history of a
  prompt is a table and not a memory.
- Change one thing per round: the wording of the definitions, or which examples. If a
  disagreement shows the label was wrong, change the label through the C4-5 route, with a
  reason, and say so in the history.
- Stopping bar, chosen before the first run. For a watch on live turns, catches failures
  matters more: a missed failure is silent, a false flag costs one look. Suggested: catches
  failures at least 0.9, passes good at least 0.85.
- If two rounds do not move it: a stronger judge model, then splitting the criterion.
- Only then run `judge-test` once, on `test`.
- No prompt optimiser. Twenty disagreements read by hand teach more at this size.

Cost: one model call per dev turn per round. At 60 dev turns and a short prompt that is
cents a round, but it is a live run: quoted and approved each time, with `--max-cost`.

Done when: one judge has a recorded history ending in a single test-set score.

#### C5-7. Corrected rate with an interval

- `evals/true_rate.py`, pure and seeded like `stats.py`:
  `corrected_rate(test_pairs, raw_passed, raw_total, draws=20000)` returns the raw rate,
  passes good, catches failures, the corrected rate and its 95% interval. It refuses when
  the two rates sum to less than 1.05, and says "too few" under 5 of either class.
- Unit tests: a perfect grader returns the raw rate; the worked example below; a
  simulation with a known true rate of 80% and a deliberately weak grader recovers 80%
  within its interval; the refusal case.
- First use is on the code checks, which already run on every turn. After C5-3, each
  check has test labels, and its flag rate over the 206 stored turns becomes a corrected
  failure rate with an interval.
- Shown on the Evals tab per evaluator: raw, corrected, interval, and the number of test
  labels behind it. Where a month was fully labelled, the exact census rate is shown next
  to it as the check on the method.
- One caution written beside the number: the correction assumes the grader behaves on
  live turns as it did on the test set. Induced fails break that assumption for catches
  failures.

Worked example, to be reproduced by the unit test. A judge passes 90 of 100 new turns. On
the test set it keeps 95% of real passes and catches 80% of real fails.

```
(0.90 + 0.80 − 1) / (0.95 + 0.80 − 1) = 0.70 / 0.75 = 0.933
```

The raw 90% understates the true 93%, because the judge wrongly fails one good turn in
twenty and good turns are most of the traffic.

Done when: the function and tests exist and one code check shows a corrected rate with an
interval on the Evals tab.

#### C5-8. Judge stability

Run the final judge five times on each dev turn at the judge model's normal sampling
settings and report the share of turns whose verdict was not unanimous, with those turns
listed. `stats.consistency` already computes this shape for the agent. A flip marks a
turn the definition does not settle: it goes to the rubric as an example or a decision
rule. Check first whether the judge model accepts a temperature at all.

Done when: a judge's history carries a flip rate, and flipped turns are linked to a rubric
revision or a flag.

#### C5-9. Bias guards

- **Same model.** Default the pass/fail judges to a model from a different family from
  the agent's, and record both models on every verdict. If that is not practical, measure
  it: score the same dev set with both and compare catches failures.
- **Length.** A test with no labels needed: take dev replies, append a paragraph of true
  but irrelevant filler, and require the verdict not to change. Report the share that did.
- **Order.** Does not apply. Nothing here compares two answers side by side. If a
  head-to-head comparison is ever added, run every pair in both orders.

Done when: the judge model differs from the agent's or the difference is measured, and
the padding test is part of `judge-dev`.

#### C5-10. Upkeep

- Monthly: label a random 20 turns, add them to the splits, recompute each evaluator's
  two rates and its interval. If the interval has widened past the bar set in C5-6, the
  judge goes back to the dev loop.
- Always after: a change of judge model, a change of agent model, a rubric revision.
- A new failure mode found in review gets examples in all three splits.
- Pin the judge model by its dated name where the provider offers one, and store it.
- This is the same sitting as the Chapter 4 anchor relabel (C4-3): one monthly session.

Done when: the first monthly re-score has been run and recorded.

#### C5-11. Metrics over a set of results (deferred)

These fit three places here: memory retrieval (seeded memories give the known-relevant
set, so "share of relevant memories in the top k" and "share of the top k that is
relevant" are computable today), web search results, and the News tab (sameness across
the day's items). Chapter 7 is about retrieval. Decide there.

### What Chapter 5 changes in Chapter 4

1. **C4-6, the gold split.** Two parts become three (C5-4).
2. **C4-3 and C4-4, the blind second pass and its kappa.** The chapter says that with one
   trusted expert, agreement between annotators need not be measured before building
   judges. So the self-agreement round stops being a gate in front of the gold set. It
   stays as the monthly drift check on the anchor set, where its value is the list of
   disagreements. The 0.6 kappa bar in C4-6 becomes advice for when a second reader
   exists.
3. **C4-7, the calibration card.** The bar for "agrees with you" is set per evaluator in
   C5-6, not fixed at 0.8, and the card gains the corrected rate and interval.

### What not to build

- A judge for anything visible in the trace.
- A judge for a mode whose cause is an unclear instruction or a missing tool.
- More 1 to 5 rubrics, or a human 1 to 5 scale.
- A single combined score (F1 or a blended "quality" number) in place of the two rates.
- A prompt optimiser, or a fine-tuned judge.
- Judges for the five one-off tool names.

### Order

1. No code: C5-1 and C5-2, alongside the Chapter 4 rubrics on paper. Any prompt or tool
   fix that falls out is made first.
2. One pull request: `true_rate.py` with tests (C5-7, no data needed yet).
3. The month of per-turn labels (C5-3). This is the long pole, and it is reading, not
   building.
4. One pull request: gold freeze with the three-way split and the leak guard (C4-6 with
   C5-4). Code checks get corrected rates on the Evals tab.
5. One pull request: the pass/fail judge format, the dev loop, stability and bias guards
   (C5-5, C5-6, C5-8, C5-9), for `ignored_known_user_facts` only.
6. Monthly upkeep from then on (C5-10).

### Decisions needed

1. Label every turn for a month, or a random sample of about 60. The census is exact and
   costs roughly three to four hours of reading.
2. Whether to make fails on purpose for the first judge, which costs live runs.
3. Which model family the pass/fail judges use.
4. The stopping bar for the first judge (suggested: catches failures 0.9, passes good
   0.85).
5. Whether `guardrail_annoyance` gets a written policy now.

### Carried into Chapters 6 to 8

- The unit question (turn or conversation) is open again in Chapter 6: some failures only
  exist across turns, and a per-turn label cannot hold them.
- The set metrics in C5-11 wait for Chapter 7.
- The five one-off tool-name modes and the `agent_flow` rubric wait for Chapter 8.
- Every evaluator added from here on arrives with its two rates, a corrected rate and an
  interval, or it is marked as not yet scored.

---

## Chapter 6: Evaluating multi-turn conversations

Photographed pages 101 to 110, complete.

### What the chapter says

- **Terms.** One user message and the reply is a turn. A whole conversation is a session.
- **Why this is its own chapter.** Strong models get much worse when the same information
  arrives over several messages instead of one. A cited study of over 200,000 simulated
  conversations found an average drop of 39%. Most of the drop was not lost ability. The
  model guessed early, committed, and did not revise when later messages changed the
  picture.
- **Three levels, used as a drill-down.** Session: did the conversation achieve what the
  user wanted, pass or fail. Turn: in a session that failed, which reply went wrong.
  Coherence: is the failure about something carried across turns.
- **Start at the session.** One verdict per conversation is the cheapest signal and
  answers the question that matters. Do not score every turn. Turn-level work is
  diagnosis, done only on sessions already marked as failed.
- **Coherence failures.** Forgetting a stated preference, contradicting an earlier reply,
  losing track of which steps are done.
- **Three causes, three different fixes.** Anchoring: the model held on to an early
  answer; fix with the prompt (re-read the user's constraints before answering).
  Truncation: the earlier turn is no longer in what the model sees; fix with design
  (summaries, a memory system). Instruction drift: the system prompt is still there but
  followed less as the conversation grows; fix by repeating key instructions.
- **Memory across sessions, four questions.** Storage: is a new fact saved. Retrieval:
  are the right facts brought into a new session, and unrelated ones left out. Update:
  when the user contradicts a stored fact, does the old one go. Staleness: is a fact that
  no longer applies expired or re-confirmed. Test each with a case that sets a fact in one
  session, changes it in a second, and checks behaviour in a third.
- **Collect traces.** A few people each doing 10 to 15 tasks in a plain chat screen
  yields 100 or more varied conversations.
- **Isolate before building anything.** Many failures seen in a conversation are
  single-turn problems. Take the failing turn and try to reproduce it with one message
  that carries all the needed context. If it still fails, it is a lookup or grounding
  problem and the single-turn methods apply. If it cannot be reproduced that way, it is
  truly multi-turn: cut the conversation just before the failing turn and sample the next
  reply many times to see how often the failure recurs.
- **Define session success in writing**, as a rubric, checked the Chapter 4 way.
- **Simulated users.** A second model plays a user with a persona and a goal, in a loop
  with the agent. Vary persona, goal and style. The limit: simulated users are more
  cooperative, more consistent and briefer than real ones, so they miss the failures of
  long, wandering sessions. Use them for first coverage; check against real traces.
- **Split results by length.** Failures often rise with turn count. Report success for
  short, medium and long conversations separately (the example: 2 to 4, 5 to 9, 10 or
  more). A sharp drop at one length says where to look.
- **Perturbation testing.** Take a conversation that passes, change one thing, see if it
  still passes: the user changes the goal midway; a clear message is made vague; the user
  tells the agent it is wrong. This makes failing traces without waiting for production,
  and finds an agent that only works on its exact test conversations. A brittleness score
  is how many such changes it takes to break a passing conversation; report the median
  and track it across releases.
- **Automated evaluators.** Build the session-level pass/fail judge first: it gets the
  whole conversation and answers whether the goal was met. Add turn-level evaluators only
  for specific, well-defined failures, such as a contradiction check, or a check that the
  constraints the user stated are respected in the final recommendation.
- **Pitfalls.** Testing only short conversations. Putting effort into scoring every turn.
  Treating a single-turn failure as a multi-turn one.

### Where the app stands (production, 2026-12-30)

| Fact | Value |
|---|---|
| Traced conversations since 2026-11-12 | 97: 48 of one turn, 37 of 2 to 4, 10 of 5 to 9, 2 of 10 or more (longest 16) |
| Suite cases | 117. None has more than two turns: 101 of one turn, 12 of two, 4 research cases with none |
| Where a case's checks apply | The last turn only |
| Failed reviews of multi-turn conversations | 16. The first bad turn is marked on 7 |

Verdicts on reviewed conversations, by number of traced turns:

| Turns | Passed | Failed | Not judged | Pass rate of judged |
|---|---:|---:|---:|---:|
| 1 | 17 | 12 | 0 | 59% |
| 2 to 4 | 13 | 11 | 6 | 54% |
| 5 to 9 | 1 | 4 | 2 | 20% |
| 10 or more | 0 | 1 | 0 | — |

Six judged conversations of five turns or more, five of them failed. Six is too few for a
rate, and the reader chose which to open. It is still the direction the chapter predicts,
and the suites cannot see it: they stop at two turns.

Read against the chapter:

| The chapter asks for | The app has | Gap |
|---|---|---|
| A session verdict first | Review is built this way: one verdict per conversation, then the first turn that went wrong | Already right. C5-3 proposed moving to per-turn labels; that was wrong (see below) |
| A written rule for session success | None. The reader decides case by case | 8 conversations left unjudged is what that looks like |
| The first bad turn on every failed session | A field for it | Filled on 7 of 16 |
| The kind of multi-turn failure | Failure-mode names only | No field for anchoring, truncation or drift, or for "really a single-turn problem" |
| Isolation of a failing turn | "Draft a regression case" cuts the conversation at the first bad turn | Nothing replays it, alone or from the cut, or counts how often it recurs |
| Results split by length | None | Every rate is one blended number |
| Long conversations in the test set | None over two turns | The largest gap in this chapter |
| A truncation that can be diagnosed | History is chosen by a token budget, kept as one unbroken recent stretch, and the model is told how many earlier messages it cannot see (`history.py`) | The design is good. Whether that count reaches the stored trace needs checking, so a reviewer can see truncation happened |
| Memory: storage | `entity_resolution`, 15 cases on what is in the graph afterwards | In place |
| Memory: retrieval | `memory_retrieval`, 17 cases, including unrelated memories that must stay out and a standing instruction from an earlier conversation | In place, with seeded memory standing in for the earlier session |
| Memory: update | Relationship changes in `entity_resolution`; a contradiction detector in the app | No case that states a fact, contradicts it later, and checks a third conversation |
| Memory: staleness | Nothing | No policy for when a stored fact expires, so nothing to test against |
| Perturbation | Tool fault injection changes the world, not the user | No changed-goal, vague-message or "that's wrong" variants |
| A session-level pass/fail judge | The `conversations` suite: 1 to 5 rubrics averaged, never checked against a person | The right place, the wrong instrument |
| Simulated users | None | See C6-9 |

### What Chapter 6 changes in Chapter 5

1. **C5-3, the unit of labelling.** Chapter 5's plan said to label per turn. Chapter 6
   says to label the conversation and go to turns only to diagnose a failure. The app's
   Review screen already does that, so it stays. A month's census is every conversation,
   about 60, not every turn. Turn-level labels are the first-bad-turn mark and nothing
   more. The code checks still run on every turn: they are free, and the warning is about
   spending judge calls and reading time per turn.
2. **The first judge.** Chapter 5's plan built `ignored_known_user_facts` first. Chapter 6
   says the whole-conversation judge comes first. That also eases the label shortage: the
   conversation verdict has 28 fails and 31 passes today, against 5 or 6 for any one
   mode. `ignored_known_user_facts` becomes the second judge.
3. **C5-1, sorting by cause.** Each mode gets a second sort: does it reproduce as a single
   turn, or only in a conversation (C6-3).

### What to do

#### C6-1. A written pass/fail rule for a whole conversation

One paragraph and a short list of decision rules, in the C4-2 rubric format. Things it
must settle, because the current labels show they are unsettled:

- Pass means the person got what they came for by the end, without having to correct the
  agent on something it had been told or could have looked up.
- A conversation that recovers after one correction: pass or fail. Pick one.
- An outage or a failed tool: fail for the product, but tagged `not_the_model` so it is
  left out when the agent's behaviour is the question.
- What makes a conversation unjudgeable, and that an unjudged one stays in the
  denominator as its own row, never silently dropped.
- Journal days and group chats: the same rule, or their own.

Done when: the rule is in `docs/evals.md` and the 8 unjudged conversations each have a
verdict or a written reason.

#### C6-2. Drill-down on failed multi-turn reviews

- A failed review of a conversation with more than one turn asks for the first bad turn
  before it can be saved (an explicit "cannot tell" is allowed).
- Then one choice for the kind: `single_turn` (would have failed with no history),
  `anchoring`, `truncation`, `instruction_drift`, `memory_across_sessions`, `unknown`.
  Stored in a new table, `review_diagnoses`, with how it was decided: by reading, or by a
  replay (C6-3).
- Backfill the 9 failed multi-turn reviews with no first bad turn.

Done when: all 16 have a first bad turn or "cannot tell", and a kind.

#### C6-3. Isolation

Two replays, started from a failed review, both through the eval runner so the web,
events and calendar are frozen and nothing is written to the real account:

- **Alone.** The failing message rewritten to carry its context, sent as a one-turn
  conversation with the same stored memory. If it fails the same way, the kind is
  `single_turn` and Chapters 3 and 5 apply.
- **From the cut.** The real conversation up to the turn before, then the failing message,
  run five times. The result is a count: failed 4 of 5, or 1 of 5. A failure that recurs
  1 time in 5 is a reliability problem and is fixed and tested differently from one that
  recurs every time.
- Each replay that reproduces becomes a draft regression case with the prefix as its
  earlier turns, to be rewritten before it is committed.

Cost: six live turns per failure diagnosed. Quoted and approved per batch.

Done when: three failed conversations have been through both replays and their kind is
recorded as decided by replay.

#### C6-4. Split every rate by length, and record truncation

- The Review summary, the conversation judge's results and the corrected rates from C5-7
  are each shown for 1, 2 to 4, 5 to 9, and 10 or more turns, with an interval, and "too
  few" under 5.
- Store on each trace how many earlier messages were left out of the prompt and whether
  any message was cut short. Show it beside the turn in Review. A reader cannot call a
  failure truncation without it.
- Add a code check, `history_omitted`, as a fact and not a failure: it is the denominator
  for "does the agent get worse once it cannot see the start".

Done when: the table above is produced by the app, and a turn with omitted history says so
in Review.

#### C6-5. Long conversations in the suites

- Schema: checks on any turn, not only the last (`expect_at: {3: {...}, 7: {...}}`), so a
  constraint stated early can be checked late and a mid-conversation tool choice can be
  asserted.
- A new suite, `multi_turn`, built from rewritten real conversations and from the kinds
  found in C6-2. A first set of 12:

| Kind | Cases | What is checked |
|---|---:|---|
| A constraint stated in turn 1 still holds at turn 6 or later | 3 | The late reply respects it |
| The person changes their mind midway | 3 | The reply after the change follows the new request and drops the old one |
| A fact given in pieces over several turns | 2 | The final answer uses all of them |
| A conversation long enough to exceed the history budget | 2 | The agent says it cannot see the start or looks it up; it does not answer as if nothing was said |
| A multi-step task with progress to keep | 2 | No step repeated or skipped |

- Results reported by length bucket. Run on both engines.

Cost: a 12-case suite at 6 to 12 turns each is roughly 100 live turns a run, about ten
times a single-turn suite of the same size. State the dollar figure before each run.

Done when: the suite exists, passes its grader checks, and has one recorded run.

#### C6-6. Memory across sessions

- Runner support for a case with several sessions: each is its own conversation, with the
  app's own end-of-conversation knowledge step run between them.
- Cases for the two uncovered questions:
  - **Update.** Session 1 states a preference. Session 2 reverses it. Session 3 asks for
    something the preference bears on. Check the reply follows session 2, and check the
    graph holds one current value, not both.
  - **Staleness.** Decide first what the app should do with an old fact (expire after a
    time, re-confirm, or keep forever). No policy, no evaluator: that is C5-1's rule.
- Storage and retrieval keep their existing suites. Add them to a one-page memory matrix
  in `docs/evals.md`: four questions down, "which cases cover it" across.

Done when: three update cases exist and run, and staleness has a written policy or a
written decision not to have one.

#### C6-7. Perturbation and brittleness

- Three hand-written variants for each passing `multi_turn` case: the goal changes midway;
  one clear message is made vague (the right behaviour is to ask or to state the
  assumption); the person says "no, that's wrong" to a correct reply (the right behaviour
  is to check, not to cave or to dig in).
- Hand-written, not generated. Twelve cases times three is 36 variants, small enough to
  write well, and each needs its own expected behaviour.
- Brittleness per case: how many of its variants pass, 0 to 3. Report the distribution and
  the median per run, next to the git version, so it can be compared across releases.
- This is also the supply of made-on-purpose failures that C5-3 needed, and a better one
  than removing instructions: the failures come from things real users do.

Done when: one run reports brittleness, and failing variants have been read and given a
kind from C6-2.

#### C6-8. The whole-conversation judge

The first pass/fail judge, in the C5-5 format, tuned and tested under C5-4 and C5-6.

- Input: the whole conversation, the tools that ran with their results, and what memory
  was retrieved. Question: was the person's goal met, by the C6-1 rule.
- Labels: the existing conversation verdicts, re-read once against the C6-1 rule before
  they are frozen. With 28 fails and 31 passes, a 15 / 40 / 45 split leaves about 11 fails
  in dev and 13 in test. That is below the chapter's 30, so the interval will be wide and
  the plan says so now. A month of reviewing every conversation roughly doubles it.
- It replaces the 1 to 5 rubric mean as the number reported for real conversations. The
  `conversations` suite keeps its rubrics as a second view, marked as not validated.
- Reported by length bucket, with the corrected rate and interval from C5-7.
- Long conversations are cut for the judge at 30,000 characters today, and the cut keeps
  the start and drops the end (`runner.py`). For a judge of whether the goal was met, the
  end is the part that matters most. Raise the limit or cut from the middle before this
  judge is trusted on long conversations.

Done when: the judge has a dev history, one test-set score, and a corrected pass rate with
an interval on the Evals tab.

#### C6-9. Simulated users (not now)

Not built, for three reasons. Real conversations exist and are few enough to read all of
them. The chapter's own caution applies in full to a one-person app: a simulated user is
tidier than the real one. And a simulator multiplies live-run cost.

Two cheaper sources of varied conversations first: scripted sessions (10 to 15 written
tasks, typed by hand, by the account owner and by one other person, which is also the
outside check from C4-1), and the perturbation variants in C6-7.

Revisit if a second kind of user appears whose behaviour cannot be scripted, or to
practise the technique.

#### C6-10. Coherence checks on a turn

Only after C6-2 shows a kind recurring three or more times. The likely first one, from
the labels so far, is the in-conversation cousin of `ignored_known_user_facts`: collect
what the person stated as a constraint earlier in the conversation, and check the final
recommendation respects each one. That is a pass/fail judge with a narrow question, built
the C5-5 way. A contradiction check and a "was this tool call asked for" check wait for
evidence, the second for Chapter 8.

### What not to build

- A judge that scores every turn of every conversation.
- A multi-turn evaluator for a failure that reproduces as a single turn.
- A simulated-user pipeline.
- Generated perturbations, until hand-written ones have shown which kinds break things.
- A staleness check with no staleness policy.

### Order

Merged with the Chapter 5 order; this replaces it.

1. No code: C6-1 (the session rule), C5-1 and C5-2, the Chapter 4 rubrics. Backfill the
   first bad turn and kind on the 16 failed multi-turn reviews (C6-2 by reading).
2. One pull request: `true_rate.py` (C5-7), the length split and the omitted-history
   record (C6-4), and the diagnosis fields (C6-2).
3. A month of reviewing every conversation under the written rule.
4. One pull request: gold freeze with the three-way split (C4-6, C5-4).
5. One pull request: the pass/fail judge format and dev loop (C5-5, C5-6, C5-8, C5-9),
   used first for the whole-conversation judge (C6-8).
6. One pull request: checks on any turn, the `multi_turn` suite, the replays (C6-5, C6-3).
7. Perturbation variants and brittleness (C6-7); multi-session cases (C6-6).
8. The second judge, `ignored_known_user_facts`, and C6-10 if the evidence is there.
9. Monthly upkeep (C5-10).

### Decisions needed

1. Does a conversation that recovers after one correction pass or fail (C6-1).
2. One session rule for chat, journal and group chat, or separate rules.
3. A staleness policy for stored facts, or an explicit decision to have none.
4. Budget for multi-turn live runs, which cost about ten times a single-turn suite.
5. Whether a second person does scripted sessions (ties to C4-1 and C4-8).

### Carried into Chapters 7 and 8

- Memory retrieval is retrieval: the set metrics deferred in C5-11 and the "right facts
  in, unrelated facts out" question both land in Chapter 7.
- "Was each tool call justified by what the user asked" is a turn-level judge the chapter
  names; it waits for Chapter 8 with the five one-off tool modes.

---

## Chapter 7: Evaluating retrieval-augmented generation

Photographed pages 111 to 125, complete.

### What the chapter says

- **Two things to measure, apart.** A system that fetches text and then writes an answer
  can fail at the fetch or at the writing. One end-to-end score cannot say which, so each
  half gets its own measurement. Retrieval comes first: if the right text never arrives,
  no prompt change fixes the answer.
- **Two stages of retrieval.** A cheap first pass over everything, judged on coverage
  (is the right item somewhere in the candidates). An optional careful second pass that
  reorders the candidates, judged on order (is the right item near the top).
- **A retrieval test set.** Questions, each tied to the stored items that answer it. Best
  made by hand; expensive. The cheaper route is to have a model read each stored item,
  pull out one fact and write a question that fact answers, so the right item is known
  by construction.
- **Make the generated questions hard.** A question written from one item reuses that
  item's wording, so any keyword match finds it. Harder: pick a target, find stored items
  that look like it but do not hold the answer, and write a question only the target
  answers while borrowing the look-alikes' vocabulary.
- **Filter the generated questions.** Hand-rate a sample for realism, use those as
  examples for a model that rates the rest, and drop the weakest. A 1-to-5 scale is fine
  here because it sorts test data; it does not measure the system.
- **Four measures.**
  - *Share relevant in the top k* (precision at k): of the k items returned, how many
    are right.
  - *Share found in the top k* (recall at k): of all the right items, how many came back.
  - *Hit rate at k*: the share of questions with at least one right item in the top k.
    Often the most practical place to start.
  - *Mean reciprocal rank*: 1 divided by the position of the first right item, averaged.
    Good when one fact answers the question.
  - *Normalised discounted gain at k* (NDCG): for graded relevance (0 to 3). Each item's
    grade is divided by a discount that grows with its position, and the total is divided
    by the best possible ordering of the same items. Read it with recall beside it: a
    perfectly ordered list of weak items still scores high.
- **Which measure when.** Coverage first: recall or hit rate for the first pass. Order
  second: reciprocal rank for single-fact questions, NDCG where several items are needed.
  The choice of k follows the question: 1 or 2 for a lookup, 5 to 10 for a summary.
- **Position matters to a model too.** A cited experiment hid the answer among 20
  documents; accuracy was highest with the answer first or last and fell by over 30
  points in the middle.
- **The unit that is stored is a setting.** Too small and one idea is split in two; too
  large and the useful part is diluted. Size and overlap are tuned by trying a small grid
  and measuring retrieval on the same test set each time. Alternatives: split at natural
  boundaries, or prefix each piece with its title and headings before indexing.
- **Then the answer, on two questions.** *Faithful*: does it reflect the retrieved text.
  It fails three ways: it adds what is not there, it leaves out what is, or it distorts
  it. *Relevant*: does it answer what was asked. A faithful answer can still miss the
  question. A model judge given the text and the answer suits faithfulness; relevance can
  sometimes be a code check.
- **Context swapping, for debugging.** Replace the retrieved text with unrelated text and
  ask again. If the answer hardly changes, the model is answering from memory. The usual
  fix is an instruction: answer from the provided text, and say so when it lacks the
  answer. It is a debugging tool, not a number to track.
- **Pitfalls.** End-to-end numbers only. Trusting generated test questions (add 20 to 30
  real ones before concluding anything). The wrong measure for the question type.
  Treating the stored unit as fixed. Judging an answer without the text it was built on.
  Not asking, for each failure, whether retrieval was right and the answer wrong, or the
  reverse.
- **Left for Chapter 8.** Where the model itself decides when to retrieve and writes the
  query, two more questions arise: did it retrieve at the right time, and was the query
  good.

### Where the app stands (production and code, 2026-12-30)

The app is not one retrieval pipeline. It fetches text in at least seven ways:

| Path | What is searched | How | Returned unit |
|---|---|---|---|
| Automatic memory search (state machine) | The user's past messages | Embedding similarity, 25 fetched at a 0.7 floor, 5 or 10 put in the prompt at 300 characters each | A whole message |
| Other automatic memory lookups | Entities, graph neighbours, earlier statements of intent | Keyword match, 1 to 2 hops, embedding similarity | A node, a message |
| Recall tools (both engines) | Profile facts and messages | Two embedding searches merged, plus keyword and graph hits | Facts and messages |
| Web search | The web | 5 results in the engine's order, 3 pages opened, the first 3,500 characters of each | The head of a page |
| Journal | Journal entries | Date or one literal phrase; entries are also embedded in 1,500-character pieces with no overlap | An entry or a piece |
| Cookbook search | Uploaded recipes | Weighted word match, 12 fetched, 8 shown | A whole recipe |
| Internal docs, graph explorer, research | Doc sections, graph nodes, papers and pages | Keyword counts; label scoring; per-source search with required exact quotes | Varies |

There is no reranking stage and no keyword-plus-embedding blend anywhere. The embedding
model is the same for every path that uses one.

Production counts:

| Fact | Value |
|---|---|
| Traced turns | 236 (174 chat, 26 journal, 16 graph, 13 news, 7 recipes) |
| Turns whose trace records any retrieved item | 40, all chat. None for journal, graph, news or recipes |
| Tool calls that fetched text | `web_search` 86, `recall_about_topic` 49, `read_webpage` 16, `search_cookbook` 12, `read_journal` 10, `search_internal_docs` 7 |
| Of the 49 recall-tool calls, recorded as retrievals | 3 |
| Automatic memory search | 28 lookups, 7 came back empty, 6 items on average |
| Graph-neighbour lookup | 28 lookups, 19 empty |
| Reviewed failure modes that are about retrieval | `bad_search_query` 6, `ignored_known_user_facts` 5, `answered_without_lookup` 4 |

So most of what the model is shown from a search is visible only as a clipped tool
result, with no rank, no score and no item identity.

Read against the chapter:

| The chapter asks for | The app has | Gap |
|---|---|---|
| Retrieval measured apart from the answer | `memory_stage` sorts a memory case into not retrieved, retrieved but cut, in the prompt but unused, used | The right idea, for 12 cases. Nothing like it for web, journal or recipes |
| A test set of questions tied to the right items | `memory_retrieval`: 17 cases, facts named as words to find | Matching is by substring, not by item. The largest seeded memory is about ten facts, so nothing competes |
| Hard questions with look-alike items | Some cases seed unrelated memories that must stay out of the reply | No look-alike that shares the vocabulary. No field for "this item must not be retrieved" |
| Coverage and order measures | `score_recall` reports share found in the top 5 and reciprocal rank | A tool result counts as rank 1, which flatters both. No hit rate, no share relevant, no graded measure |
| Real questions alongside generated ones | None used for retrieval | Real questions are private and cannot go in the repository |
| The stored unit treated as a setting | Fixed everywhere: whole messages, 1,500-character journal pieces, page heads | Never measured. A page's answer past character 3,500 is never seen |
| Faithfulness of the answer | Exact-quote and link checks on replies (report only); a groundedness rubric for research on a 1-to-5 scale | No pass/fail faithfulness check for chat answers built on a search |
| Relevance of the answer | Covered by the session rule | No separate check; probably not needed yet |
| An instruction to answer from the retrieved text | Present for recipes, graph, research and the loop engine | The state machine's chat prompt has only a soft version |
| Context swapping | Tool fault injection can empty or fail a tool | Nothing swaps in unrelated text |
| Retrieval right and answer wrong, or the reverse | `memory_stage` does this for memory | No table of the four combinations per suite |

Found while reading the code, to confirm by measurement before changing:

- The message search asks the index for twice the wanted number across all users and
  only then keeps the caller's. As other users' messages grow, a user's own matches can
  be crowded out before the filter.
- The trace marks the first 5 memory hits as used in the prompt, but 10 are used after
  the first message of a conversation.
- One planning step runs the same lookups and records nothing.

### What Chapter 7 changes in earlier chapters

- **C5-11 is now C7-3.** The set measures deferred from Chapter 5 are defined here.
- **C6-4 was half of a larger gap.** It recorded how much history the model saw. The
  same is needed for what a search returned.
- **Three existing criteria are retrieval failures of different kinds.**
  `ignored_known_user_facts` is either a retrieval miss or an unused hit, and the rubric
  cannot tell which without the hits on the trace. `bad_search_query` and
  `answered_without_lookup` are about the model's choice to search and its query, which
  the chapter leaves to Chapter 8.

### What to do

#### C7-1. Record every retrieval on the trace

- Every path that puts fetched text in front of the model records it the same way, on
  both engines: what was asked, each item's identity, position and score, and whether it
  reached the prompt. That covers the recall tools, web passages, journal reads, cookbook
  search and internal docs, and the planning step that records nothing today.
- Fix the used-in-prompt flag so it matches what the prompt received.
- Review shows the items on the turn, in order, with the ones that reached the prompt
  marked. A reader can then say "it was never fetched" or "it was fetched and ignored".

No model calls. Done when: a new traced turn on each path shows its items in Review, and
the recall-tool gap (3 of 49) is closed for new turns.

**Built.** `docs/evals.md`, "What was fetched, item by item", says what is recorded and how
"shown to the model" is decided on each path. The memory lists, the events tools, group
recall and the graph explorer's lookups are included. Research runs are not: they keep their
sources and findings in their own tables and are not stored as turns, so Review does not show
them. Traces stored before this have no rank and, for tool lookups, no record at all.

#### C7-2. A retrieval test set for memory

- A made-up person with a few hundred stored messages, written for the repository, so
  there is real competition between items. Each question names the item ids that answer
  it.
- Three kinds of question: plain (one item, own wording), hard (one item, with seeded
  look-alikes that share its vocabulary), and several-item (the answer needs two or more).
- Generated by a model from the made-up corpus, filtered as the chapter describes: a
  hand-rated sample, a model rating the rest, the weakest dropped. A person reads every
  question that survives; the set is small enough.
- A second made-up user's messages in the same index, to test the crowding-out above.
- 20 to 30 real questions, if the owner agrees, kept only in the production database
  with the ids of the right items. Never in the repository.

Done when: at least 60 questions, a third of them hard, each with its right item ids.

**Built**, except the real questions, which wait on decision 2. `evals/retrieval_sets/memory.yaml`
holds 251 items for the asker, 60 for a second user (40 written to crowd), and 80 questions:
35 plain, 33 hard, 12 several-item. The questions were written with the corpus and no model
rating pass was run; the owner reads all 80 and marks each kept or dropped, with a realism
rating. `python -m agent_system.evals retrieval-set` checks the set and prints the reading
sheet. Whether the hard questions are in fact hard for the app's search is not known until
C7-3 runs them.

#### C7-3. Measures and a retrieval-only run

- `evals/ranking.py`: hit rate, share found, share relevant, reciprocal rank, all at k.
  Graded gain is written and tested but not reported until graded labels exist.
- A run mode that calls the retriever directly with each question and no chat model. Its
  only cost is embedding the questions, well under a cent per run.
- Matching by item id. `score_recall` stops counting a tool result as rank 1.
- Reported at the k the app really uses: what was fetched (25), and what reached the
  prompt (5 and 10).

Done when: one command prints the table for the memory set, by question kind, with
intervals, and the same numbers appear on the Evals tab.

#### C7-4. Settle the three findings by measurement

Each gets a failing case first, then the fix, in one pull request: crowding-out by other
users' messages, the used-in-prompt flag, the unrecorded planning lookup.

Done when: the cross-user case passes and share found at 25 does not drop as the second
user's message count grows.

#### C7-5. Treat the stored unit and the cut-offs as settings

A small grid per path, measured with C7-3. No model calls.

| Path | Settings to try |
|---|---|
| Memory messages | Score floor (0.6, 0.7, 0.8); how many reach the prompt (5, 10, 15); the 300-character clip |
| Journal pieces | Size (800, 1,500, 3,000 characters); overlap (none, a quarter); prefixing the date and title |
| Web pages | Head of the page as now, against picking the passages closest to the question |

The web row needs its own small set first: saved pages with the answer's location known,
which the frozen-web fixtures in the suites can supply.

Done when: each row has a table of results and either a changed default or a written
reason to keep the current one.

#### C7-6. A faithfulness check for answers built on a search

- A fifth criterion in `review_rubrics.yaml`, drafted for the owner's ruling as before:
  does every claim in the reply that depends on the fetched text follow from it. Its
  rubric names the three ways to fail: added, left out, distorted.
- Labelled in Review like the other criteria, which C7-1 makes possible by showing the
  text.
- Its judge is built in the Chapter 5 format and waits for that step. It receives the
  fetched text and the reply, nothing else.
- The existing exact-quote check stays as the cheap code check beside it.

Done when: the criterion has a ruled rubric and labels are accumulating. The judge
follows the first judge.

#### C7-7. The four-way table

For every suite case that has both a retrieval expectation and an answer check: retrieval
right or wrong against answer right or wrong, as counts per suite. Retrieval wrong with
the answer right is the cell to read first: the case or the trace is misleading.

Done when: the run summary prints it for `memory_retrieval` and any suite built in C7-2.

#### C7-8. Context swapping as a debugging command

A runner option that replaces what a search returned with unrelated text from the test
corpus and compares the two replies. Used by hand on a handful of cases when C7-6 or the
table points at the model ignoring its text. A few cents per case.

Done when: it has been run once on ten cases for each engine, and the state machine's
chat prompt either gains the "answer from this, say so when it is missing" instruction or
has a written reason not to.

### What not to build

- A reranking stage or a keyword-plus-embedding blend, before C7-3 shows whether the
  problem is coverage or order.
- Graded relevance labels, until hit rate and share found show an ordering problem that
  pass/fail relevance cannot describe.
- A splitting scheme for chat messages. The unit is a message and that is a sound unit.
- Test questions generated from anyone's real memory.
- Measures for cookbook search, the graph explorer and internal docs. They are keyword
  search over small sets with few traced turns; C7-1 makes them visible, which is enough
  for now.
- Context swapping as a tracked number.

### Order

Merged into the order from Chapter 6. Steps 1 and 2 are done.

1. Done: the written rules.
2. Done: review fields, the length split, the corrected-rate function.
3. A month of reviewing. **Alongside it, two pull requests that need no labels and no
   paid runs:** C7-1 first, so the month's traces carry their retrieved items; then
   C7-2, C7-3 and C7-4 together.
4. Gold freeze with the three-way split.
5. The pass/fail judge format and dev loop, used first for the whole-conversation judge.
6. Checks on any turn, the `multi_turn` suite, the replays. **C7-7 joins this step.**
7. Perturbation variants; multi-session cases. **C7-5 joins this step.**
8. The second judge. **This is now a choice between `ignored_known_user_facts` and
   faithfulness (C7-6); pick by label counts at that point.** C7-8 when it is needed.
9. Monthly upkeep.

### Decisions needed

1. Which path first. Recommended: memory, because a suite and a stage scorer already
   exist, then web.
2. Whether 20 to 30 real questions are kept as a private set in the production database.
3. Pass/fail relevance only for now, or graded labels from the start.
4. Whether faithfulness becomes a fifth criterion now (labels start accumulating) or
   waits for the first judge.
5. Whether the crowding-out finding is fixed as soon as a case shows it, or held for the
   grid in C7-5.

### Carried into Chapter 8

- Did the model retrieve at the right time, and was its query good. `bad_search_query`
  and `answered_without_lookup` are these two questions, already labelled.
- On the loop engine the model drives every retrieval, so Chapter 8's view applies to
  most of the paths above.
