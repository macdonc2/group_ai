import { useEffect, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { AlertTriangle, ArrowLeft, Check, Loader2, Pencil, Plus, X } from 'lucide-react';
import { cn, formatTimestamp } from '../../lib/utils';
import { useReviewStore } from '../../stores/reviewStore';
import { api } from '../../lib/api';
import type {
  CheckAgreement, CriterionVerdict, DraftCase, FailureKind, ReviewCheck, ReviewRubrics, ReviewSummary, ReviewTurn, ReviewUnit,
  Rubric, TraceReview, TurnTrace,
} from '../../types';
import { TraceViewer } from './TraceViewer';
import { GroupingBoard, OpenCodingTable, RecodeGrid, StepTabs } from './ErrorAnalysis';
import { fmtMs, fmtUsd } from './treeModel';

/** The tags a review can carry, used until the rubrics have loaded. Each goes with one verdict. */
const FALLBACK_TAGS: ReviewRubrics['tags'] = [
  { name: 'needed_correction', applies_to: 'pass', meaning: 'The person had to correct the assistant once, and it then got them what they wanted.' },
  { name: 'not_the_model', applies_to: 'fail', meaning: 'An outage, a crash, a display bug or running out of credits.' },
];
const TAG_LABELS: Record<string, string> = { needed_correction: 'Needed one correction', not_the_model: 'Not the model: outage or bug' };

/** Why a multi-turn conversation failed, in the reader's words. The keys are what is stored. */
const KIND_LABELS: Record<FailureKind, string> = {
  single_turn: 'Single-turn problem: it would fail with no history',
  anchoring: 'Held on to an earlier answer',
  truncation: 'Could not see the earlier turn',
  instruction_drift: 'Stopped following its instructions',
  memory_across_sessions: 'Memory from another conversation',
  unknown: 'Read it, and cannot say',
};

/** Trace review: read one real conversation whole, write what went wrong, name it. No model is involved. */
export function ReviewView() {
  const { selectedId, detail, summary, load, step, roundStart } = useReviewStore();

  useEffect(() => {
    void load();
  }, [load]);

  if (!selectedId) {
    return (
      <div className="flex-1 min-h-0 flex flex-col">
        <StepTabs />
        {/* keyed by the round's start date: a new round starts the step afresh (selection, similarity groups) */}
        {step === 'table' ? <OpenCodingTable /> : step === 'group' ? <GroupingBoard key={roundStart} /> : step === 'recode' ? <RecodeGrid key={roundStart} /> : <SummaryPanel summary={summary} />}
      </div>
    );
  }
  if (!detail) {
    return <div className="flex-1 flex items-center justify-center"><Loader2 className="animate-spin text-slate-400" /></div>;
  }
  return <ReviewDetail key={detail.id} detail={detail} known={(summary?.modes ?? []).map((m) => m.mode)} />;
}

/** One conversation and its review form. They share which turn went wrong, so it lives here. */
function ReviewDetail({ detail, known }: { detail: ReviewUnit; known: string[] }) {
  const select = useReviewStore((s) => s.select);
  const rubrics = useReviewStore((s) => s.rubrics);
  const [passed, setPassed] = useState<boolean | null>(detail.review?.passed ?? null);
  const [firstBad, setFirstBad] = useState<string | null>(detail.review?.first_bad_trace_id ?? null);
  const multi = detail.kind === 'conversation' && detail.turns.length > 1;
  const last = detail.turns[detail.turns.length - 1];
  const totalMs = detail.turns.reduce((n, t) => n + (t.trace?.total_ms ?? 0), 0);
  const cost = detail.turns.reduce((n, t) => n + (t.trace?.usage?.cost_usd ?? 0), 0);
  const markBad = (traceId: string) => {
    setFirstBad(firstBad === traceId ? null : traceId);
    setPassed(false); // pointing at a turn that went wrong means the conversation failed
  };

  return (
    <div className="flex-1 min-h-0 flex flex-col lg:flex-row">
      <div className="flex-1 min-w-0 min-h-0 overflow-y-auto">
        <div className="p-3 pb-0 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
          <button onClick={() => select(null)} className="inline-flex items-center gap-1 hover:text-slate-800 dark:hover:text-slate-200">
            <ArrowLeft size={13} /> Back
          </button>
          <span className="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 font-medium text-slate-700 dark:text-slate-200">{detail.source}</span>
          <span>{detail.turns.length} {detail.turns.length === 1 ? 'turn' : 'turns'}</span>
          {last?.created_at && <span>{formatTimestamp(new Date(last.created_at + 'Z'))}</span>}
          <span>{fmtMs(totalMs)}</span>
          <span>{fmtUsd(cost)}</span>
        </div>
        <ol className="p-3 space-y-3">
          {detail.turns.map((turn, i) => (
            <TurnCard
              key={turn.trace_id ?? `text-${i}`}
              turn={turn}
              index={i}
              numbered={multi}
              checks={(detail.checks ?? []).filter((c) => c.turn === i)}
              isFirstBad={!!turn.trace_id && turn.trace_id === firstBad}
              onMarkBad={multi && turn.trace_id ? () => markBad(turn.trace_id as string) : undefined}
            />
          ))}
        </ol>
      </div>
      <div className="lg:w-96 shrink-0 border-t lg:border-t-0 lg:border-l border-slate-200 dark:border-slate-700 overflow-y-auto">
        <ReviewForm
          review={detail.review}
          rubrics={rubrics}
          addOn={rubrics?.session.add_ons[detail.source] ?? null}
          known={known}
          passed={passed}
          setPassed={(v) => { setPassed(v); if (v !== false) setFirstBad(null); }}
          firstBad={multi ? firstBad : null}
          firstBadLabel={firstBad ? `Turn ${detail.turns.findIndex((t) => t.trace_id === firstBad) + 1}` : null}
          askForTurn={multi}
          unitLabel={detail.kind === 'conversation' ? 'conversation' : 'turn'}
        />
        {detail.review?.passed === false && <DraftCasePanel unitId={detail.id} />}
      </div>
    </div>
  );
}

function TurnCard({ turn, index, numbered, checks, isFirstBad, onMarkBad }: {
  turn: ReviewTurn; index: number; numbered: boolean; checks: ReviewCheck[]; isFirstBad: boolean; onMarkBad?: () => void;
}) {
  const trace = turn.trace;
  const tools = trace?.tool_calls ?? [];
  const retrievals = trace?.retrievals ?? [];
  return (
    <li className={cn('rounded-lg border p-3 space-y-3 text-sm', isFirstBad ? 'border-red-500 ring-1 ring-red-500' : 'border-slate-200 dark:border-slate-700')}>
      {(numbered || onMarkBad) && (
        <div className="flex items-center gap-2 text-xs text-slate-500">
          {numbered && <span className="font-semibold text-slate-700 dark:text-slate-200">Turn {index + 1}</span>}
          {trace && <span>{fmtMs(trace.total_ms)} · {tools.length} tool {tools.length === 1 ? 'call' : 'calls'}</span>}
          {!trace && <span>from before tracing: text only</span>}
          {onMarkBad && (
            <button
              type="button"
              aria-pressed={isFirstBad}
              onClick={onMarkBad}
              className={cn('ml-auto rounded border px-2 py-0.5', isFirstBad ? 'border-red-600 bg-red-600 text-white' : 'border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-800')}
            >
              {isFirstBad ? 'First went wrong here' : 'Went wrong here first'}
            </button>
          )}
        </div>
      )}
      {trace?.error && (
        <div className="flex items-start gap-2 rounded border border-red-300 dark:border-red-800 bg-red-50 dark:bg-red-950/40 px-3 py-2 text-xs text-red-800 dark:text-red-200">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" />
          <span>The turn ended with an error: <span className="font-mono">{trace.error}</span></span>
        </div>
      )}
      {trace?.history && (trace.history.omitted > 0 || trace.history.clipped > 0) && (
        <p className="rounded border border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/40 px-3 py-2 text-xs text-amber-900 dark:text-amber-100">
          {trace.history.omitted > 0 && (
            <>The model could not see {trace.history.omitted} earlier {trace.history.omitted === 1 ? 'message' : 'messages'} of this conversation on this turn ({trace.history.shown} shown). </>
          )}
          {trace.history.clipped > 0 && <>{trace.history.clipped} long {trace.history.clipped === 1 ? 'message was' : 'messages were'} cut short.</>}
        </p>
      )}
      <Block title="Asked">
        <p className="whitespace-pre-wrap">{turn.user || <span className="text-slate-400">(nothing recorded)</span>}</p>
      </Block>
      <Block title="Answered">
        {turn.response ? (
          <div className="prose prose-sm dark:prose-invert max-w-none">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{turn.response}</ReactMarkdown>
          </div>
        ) : (
          <p className="text-slate-400">(no reply recorded)</p>
        )}
      </Block>
      {tools.length > 0 && (
        <Block title="Tools called, in order">
          <div className="space-y-1">
            {tools.map((call, i) => (
              <details key={i} className="rounded border border-slate-200 dark:border-slate-700">
                <summary className="cursor-pointer px-2 py-1.5 text-xs flex items-center gap-2">
                  {call.success ? <Check size={12} className="text-emerald-600" /> : <X size={12} className="text-red-600" />}
                  <span className="font-mono font-medium">{call.tool}</span>
                  <span className="text-slate-400 truncate">{JSON.stringify(call.arguments)}</span>
                  <span className="ml-auto text-slate-400 shrink-0">{fmtMs(call.duration_ms)}</span>
                </summary>
                <pre className="text-[11px] leading-4 whitespace-pre-wrap break-words bg-slate-50 dark:bg-slate-900 p-2 max-h-64 overflow-auto">
                  {JSON.stringify(call.arguments, null, 2)}
                  {'\n\n'}
                  {call.result ?? '(no result recorded)'}
                </pre>
              </details>
            ))}
          </div>
        </Block>
      )}
      {checks.length > 0 && (
        <Block title="Automatic check: search queries">
          <ul className="space-y-1 text-xs">
            {checks.map((c, i) => (
              <li key={i} className={cn('rounded border px-2 py-1.5', c.failed ? 'border-amber-400 dark:border-amber-600 bg-amber-50 dark:bg-amber-950/40 text-amber-900 dark:text-amber-100' : 'border-slate-200 dark:border-slate-700 text-slate-500')}>
                <span className="font-mono break-words">{c.query}</span>
                {c.numbers.length > 0 && <div className="mt-0.5">Numbers the model was not given: <span className="font-semibold">{c.numbers.join(', ')}</span>. An answer may have been typed into the search.</div>}
                {c.names.length > 0 && <div className="mt-0.5">Names it was not given (a hint, often fine): {c.names.join(', ')}</div>}
              </li>
            ))}
          </ul>
        </Block>
      )}
      {retrievals.length > 0 && (
        <Block title="Looked up">
          <div className="space-y-1">
            {retrievals.map((r, i) => {
              const total = r.total ?? r.hits.length;
              const flagged = r.hits.some((hit) => hit.used_in_prompt !== undefined);
              const shown = r.hits.filter((hit) => hit.used_in_prompt === true).length;
              return (
                <details key={i} className="rounded border border-slate-200 dark:border-slate-700">
                  <summary className="cursor-pointer px-2 py-1.5 text-xs flex items-center gap-2">
                    <span className="font-mono font-medium">{r.source}</span>
                    <span className="text-slate-500 truncate">{r.query}</span>
                    <span className={cn('ml-auto shrink-0', total === 0 ? 'text-amber-700 dark:text-amber-400' : 'text-slate-400')}>
                      {total === 0 ? 'nothing found' : flagged ? `${total} found · ${shown} shown to the model` : `${total} found`}
                    </span>
                  </summary>
                  <ol className="text-[11px] leading-4 p-2 space-y-1.5 max-h-72 overflow-auto">
                    {r.hits.length === 0 && <li className="text-slate-400">Nothing found.</li>}
                    {r.hits.map((hit, j) => (
                      <li key={j} className={cn('flex gap-2', hit.used_in_prompt === false && 'text-slate-400')}>
                        <span className="w-5 shrink-0 text-right tabular-nums text-slate-400">{hit.rank ?? j + 1}</span>
                        <span className="min-w-0 flex-1">
                          <span className="flex flex-wrap items-center gap-x-2 text-[10px] text-slate-500">
                            {hit.used_in_prompt === true && <span className="font-semibold text-emerald-700 dark:text-emerald-400">shown to the model</span>}
                            {hit.used_in_prompt === false && <span className="font-semibold">not shown</span>}
                            {hit.type && <span>{hit.type}</span>}
                            {typeof hit.score === 'number' && <span className="tabular-nums">score {hit.score.toFixed(2)}</span>}
                            {hit.truncated && <span>cut for length</span>}
                            {(hit.name || hit.url) && <span className="truncate" title={hit.url}>{hit.name || hit.url}</span>}
                          </span>
                          <span className="block whitespace-pre-wrap break-words">{hit.content ?? JSON.stringify(hit)}</span>
                        </span>
                      </li>
                    ))}
                    {total > r.hits.length && <li className="text-slate-400">{total - r.hits.length} more not kept on the trace.</li>}
                  </ol>
                </details>
              );
            })}
          </div>
        </Block>
      )}
      {trace && <FullTrace turn={turn} trace={trace} />}
    </li>
  );
}

/** The step-by-step viewer is heavy, so it is only built when opened. */
function FullTrace({ turn, trace }: { turn: ReviewTurn; trace: TurnTrace }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="rounded border border-slate-200 dark:border-slate-700" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="cursor-pointer px-2 py-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300">Full trace: steps, model calls, timing</summary>
      {open && (
        <div className="h-[640px] border-t border-slate-200 dark:border-slate-700">
          <TraceViewer turns={[{ user: turn.user, response: turn.response, trace }]} />
        </div>
      )}
    </details>
  );
}

/** A starting point for an eval case from this failed conversation. Nothing is saved: it is text to copy and rewrite. */
function DraftCasePanel({ unitId }: { unitId: string }) {
  const [draft, setDraft] = useState<DraftCase | null>(null);
  const [state, setState] = useState<'idle' | 'loading' | 'copied' | 'error'>('idle');
  const load = async () => {
    setState('loading');
    try {
      setDraft(await api.evals.draftCase(unitId));
      setState('idle');
    } catch {
      setState('error');
    }
  };
  return (
    <div className="p-3 pt-0 space-y-2 text-xs">
      {!draft ? (
        <button type="button" onClick={() => void load()} disabled={state === 'loading'} className="w-full rounded border border-slate-300 dark:border-slate-600 py-1.5 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50">
          {state === 'loading' ? 'Drafting…' : 'Draft a regression case'}
        </button>
      ) : (
        <>
          <p className="rounded border border-amber-400 dark:border-amber-600 bg-amber-50 dark:bg-amber-950/40 px-2 py-1.5 text-amber-900 dark:text-amber-100">{draft.warning}</p>
          <p className="text-slate-500">
            Uses {draft.turns_kept} of {draft.turns_total} {draft.turns_total === 1 ? 'turn' : 'turns'}: up to the first one that went wrong. Based on the review as last saved.
          </p>
          <pre className="whitespace-pre-wrap break-words rounded bg-slate-50 dark:bg-slate-900 p-2 max-h-80 overflow-auto text-[11px] leading-4">{draft.yaml}</pre>
          <button
            type="button"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(draft.yaml);
                setState('copied');
              } catch {
                setState('error');
              }
            }}
            className="w-full rounded border border-slate-300 dark:border-slate-600 py-1.5 hover:bg-slate-50 dark:hover:bg-slate-800"
          >
            {state === 'copied' ? 'Copied' : 'Copy'}
          </button>
        </>
      )}
      {state === 'error' && <p className="text-red-600 dark:text-red-400">That did not work. Select the text and copy it by hand.</p>}
    </div>
  );
}

/** How the search check lines up with the reader's own labels for one failure mode. */
function CheckCard({ modes }: { modes: string[] }) {
  const select = useReviewStore((s) => s.select);
  const guess = modes.find((m) => m.includes('search')) ?? '';
  const [mode, setMode] = useState(guess);
  const [out, setOut] = useState<CheckAgreement | null>(null);
  useEffect(() => {
    let live = true;
    if (!mode) return;
    api.evals.reviewChecks(mode).then((r) => { if (live) setOut(r); }).catch(() => { if (live) setOut(null); });
    return () => { live = false; };
  }, [mode]);
  const shown = mode ? out : null;
  return (
    <div>
      <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Automatic check against your labels</h3>
      <div className="rounded border border-slate-200 dark:border-slate-700 p-3 space-y-2 text-xs">
        <p className="text-slate-600 dark:text-slate-300 leading-relaxed">
          The search check flags a web search whose query carries a number the model was not given. Pick the failure mode it should match:
        </p>
        <select value={mode} onChange={(e) => setMode(e.target.value)} aria-label="Failure mode to compare with" className="rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1">
          <option value="">Choose a failure mode</option>
          {modes.map((m) => <option key={m} value={m}>{m}</option>)}
        </select>
        {shown && (
          <>
            <p>
              Of {shown.units_with_a_search} reviewed {shown.units_with_a_search === 1 ? 'conversation' : 'conversations'} that searched the web, you marked {shown.labelled} with this failure.
              The check caught <span className="font-semibold">{shown.caught} of {shown.labelled}</span> and flagged{' '}
              <span className="font-semibold">{shown.false_alarms}</span> you did not mark.
            </p>
            {shown.units.length > 0 && (
              <ul className="space-y-0.5">
                {shown.units.map((u) => (
                  <li key={u.id}>
                    <button onClick={() => void select(u.id)} className="underline text-left">
                      {u.flagged && u.labelled ? 'Caught' : u.flagged ? 'Flagged, not marked by you' : 'Missed'}
                    </button>
                    <span className="text-slate-400"> · you {u.passed ? 'passed' : 'failed'} it</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="text-slate-400 leading-snug">{shown.note}</p>
          </>
        )}
      </div>
    </div>
  );
}

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">{title}</h3>
      {children}
    </section>
  );
}

function RuleList({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <div className="font-semibold">{title}</div>
      <ul className="list-disc pl-4 space-y-0.5">
        {items.map((item, i) => <li key={i}>{item}</li>)}
      </ul>
    </div>
  );
}

/** A written rule, folded away until the reader wants it. */
function RubricDetails({ label, rubric, children }: { label: string; rubric: Rubric; children?: React.ReactNode }) {
  return (
    <details className="rounded border border-slate-200 dark:border-slate-700 text-xs">
      <summary className="cursor-pointer px-2 py-1.5 text-slate-600 dark:text-slate-300">{label}</summary>
      <div className="px-2 pb-2 space-y-2 leading-snug text-slate-700 dark:text-slate-200">
        <RuleList title="Pass when" items={rubric.pass_when} />
        <RuleList title="Fail when" items={rubric.fail_when} />
        <RuleList title="Decision rules" items={rubric.decision_rules} />
        <p><span className="font-semibold">Tiebreaker.</span> {rubric.tiebreaker}</p>
        {children}
        <div>
          <div className="font-semibold">Examples (made up)</div>
          <ul className="space-y-1">
            {rubric.examples.map((example, i) => (
              <li key={i}>
                <span className={cn('font-semibold', example.verdict === 'pass' ? 'text-emerald-700 dark:text-emerald-400' : 'text-red-700 dark:text-red-400')}>
                  {example.verdict === 'pass' ? 'Pass' : 'Fail'}.
                </span>{' '}
                {example.case} <span className="text-slate-500">{example.why}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </details>
  );
}

function ReviewForm({ review, rubrics, addOn, known, passed, setPassed, firstBad, firstBadLabel, askForTurn, unitLabel }: {
  review: TraceReview | null;
  rubrics: ReviewRubrics | null;
  addOn: string | null; // the extra line of the session rule for this feature (journal, group)
  known: string[];
  passed: boolean | null;
  setPassed: (v: boolean | null) => void;
  firstBad: string | null;
  firstBadLabel: string | null;
  askForTurn: boolean;
  unitLabel: string;
}) {
  const { save, saving, error } = useReviewStore();
  const [note, setNote] = useState(review?.note ?? '');
  const [modes, setModes] = useState<string[]>(review?.failure_modes ?? []);
  const [draft, setDraft] = useState('');
  const [saved, setSaved] = useState(false);
  const [tags, setTags] = useState<string[]>(review?.tags ?? []);
  const [criteria, setCriteria] = useState<Record<string, CriterionVerdict>>(review?.criteria ?? {});
  const [cannotTell, setCannotTell] = useState(review?.diagnosis?.cannot_tell ?? false);
  const [kind, setKind] = useState<FailureKind | ''>(review?.diagnosis?.kind ?? '');
  const criterionNames = (rubrics?.criteria ?? []).map((c) => c.name);
  const tagChoices = (rubrics?.tags ?? FALLBACK_TAGS).filter((t) => passed !== null && t.applies_to === (passed ? 'pass' : 'fail'));

  const clean = (name: string) => name.toLowerCase().split(/\s+/).filter(Boolean).join(' ').slice(0, 60);
  const toggle = (name: string) => {
    const mode = clean(name);
    if (!mode) return;
    setSaved(false);
    const has = modes.includes(mode);
    setModes((cur) => (cur.includes(mode) ? cur.filter((m) => m !== mode) : [...cur, mode].slice(0, 8)));
    if (criterionNames.includes(mode)) {
      // a chip for a criterion is that criterion failing; removing the chip withdraws the verdict
      setCriteria((cur) => {
        const next = { ...cur };
        if (has) delete next[mode];
        else next[mode] = 'fail';
        return next;
      });
    }
    if (passed === true) setPassed(false); // naming a failure mode means the turn failed
  };
  /** A verdict on one criterion, apart from the conversation's. Clicking the set one clears it. */
  const setCriterion = (name: string, verdict: CriterionVerdict) => {
    setSaved(false);
    const next = criteria[name] === verdict ? null : verdict;
    setCriteria((cur) => {
      const out = { ...cur };
      if (next) out[name] = next;
      else delete out[name];
      return out;
    });
    // on a failed conversation, a failed criterion is also one of its failure modes
    if (passed === false) setModes((cur) => (next === 'fail' ? (cur.includes(name) ? cur : [...cur, name].slice(0, 8)) : cur.filter((m) => m !== name)));
  };
  const toggleTag = (name: string) => {
    setSaved(false);
    setTags((cur) => (cur.includes(name) ? cur.filter((t) => t !== name) : [...cur, name]));
  };
  const addDraft = () => {
    if (!clean(draft)) return;
    if (!modes.includes(clean(draft))) toggle(draft);
    setDraft('');
  };
  const submit = async (thenNext: boolean) => {
    const pending = clean(draft);
    const all = pending && !modes.includes(pending) ? [...modes, pending] : modes;
    const ok = await save({
      passed, note, failure_modes: passed === true ? [] : all, first_bad_trace_id: passed === false ? firstBad : null,
      tags: tagChoices.map((t) => t.name).filter((t) => tags.includes(t)), criteria,
      diagnosis: { cannot_tell: cannotTell && !firstBad, kind: kind || null, decided_by: review?.diagnosis?.decided_by ?? 'reading' },
    }, thenNext);
    if (ok && !thenNext) setSaved(true);
  };
  const suggestions = known.filter((m) => !modes.includes(m));

  return (
    <form
      className="p-3 space-y-3 text-sm"
      onSubmit={(e) => { e.preventDefault(); void submit(true); }}
      onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void submit(true); } }}
    >
      <label className="block">
        <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">What happened</span>
        <textarea
          value={note}
          onChange={(e) => { setNote(e.target.value); setSaved(false); }}
          rows={5}
          maxLength={4000}
          placeholder={`In your own words: what went wrong in this ${unitLabel}, or why it is fine. Write this before picking a name.`}
          className="mt-1 w-full rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1.5 text-sm"
        />
      </label>

      <div>
        <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Verdict</span>
        <div className="mt-1 grid grid-cols-2 gap-2">
          <button
            type="button"
            aria-pressed={passed === true}
            onClick={() => { setPassed(passed === true ? null : true); setModes([]); setSaved(false); }}
            className={cn('rounded border px-3 py-2 font-medium inline-flex items-center justify-center gap-1.5',
              passed === true ? 'border-emerald-600 bg-emerald-600 text-white' : 'border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-800')}
          >
            <Check size={15} /> Pass
          </button>
          <button
            type="button"
            aria-pressed={passed === false}
            onClick={() => {
              if (passed !== false) {
                const failedCriteria = criterionNames.filter((name) => criteria[name] === 'fail');
                setModes((cur) => [...cur, ...failedCriteria.filter((name) => !cur.includes(name))].slice(0, 8));
              }
              setPassed(passed === false ? null : false);
              setSaved(false);
            }}
            className={cn('rounded border px-3 py-2 font-medium inline-flex items-center justify-center gap-1.5',
              passed === false ? 'border-red-600 bg-red-600 text-white' : 'border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-800')}
          >
            <X size={15} /> Fail
          </button>
        </div>
        {rubrics && (
          <div className="mt-2">
            <RubricDetails label={`The rule: ${rubrics.session.question}`} rubric={rubrics.session}>
              <p><span className="font-semibold">No verdict when.</span> {rubrics.session.unjudged_when}</p>
              {addOn && <p><span className="font-semibold">For this feature.</span> {addOn}</p>}
            </RubricDetails>
          </div>
        )}
        {tagChoices.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {tagChoices.map((tag) => (
              <button key={tag.name} type="button" aria-pressed={tags.includes(tag.name)} title={tag.meaning} onClick={() => toggleTag(tag.name)}
                className={cn('rounded-full border px-2.5 py-1 text-xs', tags.includes(tag.name)
                  ? 'border-slate-700 bg-slate-700 text-white dark:border-slate-200 dark:bg-slate-200 dark:text-slate-900'
                  : 'border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800')}>
                {TAG_LABELS[tag.name] ?? tag.name}
              </button>
            ))}
          </div>
        )}
      </div>

      {askForTurn && passed === false && (
        <div className="space-y-2">
          <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Where and why it went wrong</span>
          <p className={cn('rounded border px-2 py-1.5 text-xs', firstBadLabel ? 'border-red-300 dark:border-red-800 text-red-800 dark:text-red-200' : 'border-dashed border-slate-300 dark:border-slate-600 text-slate-500')}>
            {firstBadLabel
              ? `First went wrong at ${firstBadLabel}. That turn is the one to keep as a regression case.`
              : 'Which turn went wrong first? Mark it on the left with "Went wrong here first".'}
          </p>
          {!firstBadLabel && (
            <label className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
              <input type="checkbox" checked={cannotTell} onChange={(e) => { setCannotTell(e.target.checked); setSaved(false); }} />
              I cannot tell which turn went wrong first
            </label>
          )}
          <label className="block text-xs">
            <span className="text-slate-600 dark:text-slate-300">What kind of failure was it?</span>
            <select value={kind} onChange={(e) => { setKind(e.target.value as FailureKind | ''); setSaved(false); }}
              className="mt-1 w-full rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1">
              <option value="">Not decided yet</option>
              {(rubrics?.failure_kinds ?? (Object.keys(KIND_LABELS) as FailureKind[])).map((k) => (
                <option key={k} value={k}>{KIND_LABELS[k] ?? k}</option>
              ))}
            </select>
          </label>
        </div>
      )}

      {rubrics && rubrics.criteria.length > 0 && (
        <div>
          <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Criteria with a written rule</span>
          <p className="text-[11px] text-slate-500 leading-snug mt-0.5">
            Judge each one on its own, where it applies. A {unitLabel} can pass while one of these fails.
          </p>
          <div className="mt-2 space-y-2">
            {rubrics.criteria.map((criterion) => (
              <div key={criterion.name} className="rounded border border-slate-200 dark:border-slate-700 p-2 space-y-1.5">
                <div className="flex items-center gap-1.5">
                  <span className="flex-1 min-w-0 truncate font-mono text-xs" title={criterion.name}>{criterion.name}</span>
                  {(['pass', 'fail'] as const).map((verdict) => (
                    <button key={verdict} type="button" aria-pressed={criteria[criterion.name] === verdict}
                      aria-label={`${criterion.name}: ${verdict}`} onClick={() => setCriterion(criterion.name, verdict)}
                      className={cn('rounded border px-2 py-0.5 text-xs', criteria[criterion.name] === verdict
                        ? (verdict === 'pass' ? 'border-emerald-600 bg-emerald-600 text-white' : 'border-red-600 bg-red-600 text-white')
                        : 'border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-800')}>
                      {verdict === 'pass' ? 'Pass' : 'Fail'}
                    </button>
                  ))}
                </div>
                <RubricDetails label={criterion.question} rubric={criterion} />
              </div>
            ))}
          </div>
        </div>
      )}

      {passed !== true && (
        <div>
          <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Failure modes</span>
          <p className="text-[11px] text-slate-500 leading-snug mt-0.5">A short name for each thing that went wrong. Reuse a name when you see the same thing again.</p>
          {modes.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {modes.map((mode) => (
                <button key={mode} type="button" onClick={() => toggle(mode)} title="Remove"
                  className="inline-flex items-center gap-1 rounded-full bg-red-600 text-white px-2.5 py-1 text-xs">
                  {mode} <X size={11} />
                </button>
              ))}
            </div>
          )}
          <div className="mt-2 flex gap-1.5">
            <input
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey) { e.preventDefault(); addDraft(); } }}
              maxLength={60}
              placeholder="New name, then Enter"
              aria-label="New failure mode"
              className="flex-1 min-w-0 rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1 text-xs"
            />
            <button type="button" onClick={addDraft} className="rounded border border-slate-300 dark:border-slate-600 px-2 hover:bg-slate-50 dark:hover:bg-slate-800" aria-label="Add failure mode">
              <Plus size={14} />
            </button>
          </div>
          {suggestions.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              {suggestions.map((mode) => (
                <button key={mode} type="button" onClick={() => toggle(mode)}
                  className="rounded-full border border-slate-300 dark:border-slate-600 px-2.5 py-1 text-xs text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800">
                  {mode}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {error && <p className="text-xs text-red-600 dark:text-red-400 break-words">{error}</p>}
      <div className="flex items-center gap-2">
        <button type="submit" disabled={saving} className="flex-1 rounded bg-blue-600 text-white py-2 font-medium hover:bg-blue-700 disabled:opacity-50">
          {saving ? 'Saving…' : 'Save and next'}
        </button>
        <button type="button" disabled={saving} onClick={() => void submit(false)} className="rounded border border-slate-300 dark:border-slate-600 px-3 py-2 hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-50">
          Save
        </button>
      </div>
      <p className="text-[11px] text-slate-400 leading-snug">
        {saved ? 'Saved. ' : ''}Ctrl or ⌘ + Enter saves and opens the next one not yet reviewed. Saving with everything empty removes the review.
      </p>
    </form>
  );
}

function SummaryPanel({ summary }: { summary: ReviewSummary | null }) {
  const { setFilter, renameMode, mode: activeMode } = useReviewStore();
  const [editing, setEditing] = useState<string | null>(null);
  const [name, setName] = useState('');
  if (!summary) return <div className="flex-1 flex items-center justify-center"><Loader2 className="animate-spin text-slate-400" /></div>;
  const traces = summary.sources.reduce((n, s) => n + s.traces, 0);

  return (
    <div className="flex-1 overflow-y-auto p-4 sm:p-6">
      <div className="max-w-3xl mx-auto space-y-5 text-sm">
        <div>
          <h2 className="text-lg font-semibold">Trace review</h2>
          <p className="text-slate-500 dark:text-slate-400 mt-1 leading-relaxed">
            Read your own real conversations whole, write what went wrong, and give each failure a short name. A chat counts once however many turns it has. The counts below
            then say which failures are worth an evaluator or a fix. Nothing here calls a model.
          </p>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          <Tile label="Reviewed" value={`${summary.reviewed}`} sub={`of ${traces} conversations`} />
          <Tile label="Passed" value={`${summary.passed}`} sub={summary.tags?.needed_correction ? `${summary.tags.needed_correction} needed a correction` : undefined} />
          <Tile label="Failed" value={`${summary.failed}`} sub={[
            summary.failed_without_mode ? `${summary.failed_without_mode} not yet named` : '',
            summary.tags?.not_the_model ? `${summary.tags.not_the_model} not the model` : '',
          ].filter(Boolean).join(' · ') || undefined} />
          <Tile label="Note only" value={`${summary.undecided}`} sub="no verdict yet" />
        </div>

        {summary.reviewed === 0 ? (
          <p className="rounded border border-dashed border-slate-300 dark:border-slate-600 p-4 text-slate-500">
            Nothing reviewed yet. Pick a conversation from the list to start. The list is in a fixed shuffled order, so reading
            from the top samples across the whole period and not only the newest ones.
          </p>
        ) : (
          <p className={cn('rounded border px-3 py-2 text-xs leading-relaxed',
            summary.settled ? 'border-emerald-300 dark:border-emerald-800 bg-emerald-50 dark:bg-emerald-950/40 text-emerald-900 dark:text-emerald-200'
              : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300')}>
            {summary.modes.length === 0
              ? 'No failure modes named yet.'
              : summary.settled
                ? `The last ${summary.reviews_since_new_mode} reviews added no new failure mode, so the list has probably settled. That is a rule of thumb about what you read, not proof that nothing else goes wrong.`
                : `${summary.reviews_since_new_mode} ${summary.reviews_since_new_mode === 1 ? 'review' : 'reviews'} since the last new failure mode. Keep reading until about ${summary.settled_after} in a row add nothing new.`}
          </p>
        )}

        {summary.modes.length > 0 && (
          <div>
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Failure modes, most common first</h3>
            <div className="rounded border border-slate-200 dark:border-slate-700 divide-y divide-slate-200 dark:divide-slate-700">
              {summary.modes.map((m) => (
                <div key={m.mode} className="flex items-center gap-3 px-3 py-2">
                  {editing === m.mode ? (
                    <form className="flex-1 flex gap-1.5" onSubmit={async (e) => { e.preventDefault(); if (name.trim()) await renameMode(m.mode, name); setEditing(null); }}>
                      <input autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={60} aria-label={`New name for ${m.mode}`}
                        className="flex-1 min-w-0 rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1 text-xs" />
                      <button className="rounded bg-blue-600 text-white px-2 text-xs">Rename</button>
                      <button type="button" onClick={() => setEditing(null)} className="text-xs text-slate-500 px-1">Cancel</button>
                    </form>
                  ) : (
                    <>
                      <button
                        onClick={() => setFilter({ show: 'all', mode: m.mode })}
                        className={cn('flex-1 min-w-0 text-left truncate hover:underline', activeMode === m.mode && 'font-semibold')}
                        title="List the conversations with this failure mode"
                      >
                        {m.mode}
                      </button>
                      <span className="hidden sm:block w-32 h-1.5 rounded bg-slate-100 dark:bg-slate-800 overflow-hidden">
                        <span className="block h-full bg-red-500" style={{ width: `${Math.round((m.share_of_failed ?? 0) * 100)}%` }} />
                      </span>
                      <span className="font-mono text-xs w-20 text-right tabular-nums">
                        {m.count}{m.share_of_failed != null ? ` · ${Math.round(m.share_of_failed * 100)}%` : ''}
                      </span>
                      <button onClick={() => { setEditing(m.mode); setName(m.mode); }} className="p-1 rounded text-slate-400 hover:text-slate-700 dark:hover:text-slate-200" aria-label={`Rename ${m.mode}`} title="Rename, or merge into another name">
                        <Pencil size={13} />
                      </button>
                    </>
                  )}
                </div>
              ))}
            </div>
            <p className="text-[11px] text-slate-400 mt-1 leading-snug">
              The percentage is the share of failed conversations that carry the name; one can carry several. Renaming onto
              an existing name merges the two.
            </p>
          </div>
        )}

        {summary.by_length && summary.reviewed > 0 && (
          <div>
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">By conversation length</h3>
            <div className="rounded border border-slate-200 dark:border-slate-700 overflow-x-auto">
              <table className="w-full text-xs tabular-nums">
                <thead>
                  <tr className="text-left text-slate-500 border-b border-slate-200 dark:border-slate-700">
                    <th className="px-3 py-1.5 font-medium">Turns</th>
                    <th className="px-3 py-1.5 font-medium text-right">Reviewed</th>
                    <th className="px-3 py-1.5 font-medium text-right">Passed</th>
                    <th className="px-3 py-1.5 font-medium text-right">Failed</th>
                    <th className="px-3 py-1.5 font-medium text-right">No verdict</th>
                    <th className="px-3 py-1.5 font-medium text-right">Pass rate (95% interval)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-700">
                  {summary.by_length.map((row) => (
                    <tr key={row.turns}>
                      <td className="px-3 py-1.5 font-medium">{row.turns}</td>
                      <td className="px-3 py-1.5 text-right">{row.reviewed}</td>
                      <td className="px-3 py-1.5 text-right">{row.passed}</td>
                      <td className="px-3 py-1.5 text-right">{row.failed}</td>
                      <td className="px-3 py-1.5 text-right">{row.undecided}</td>
                      <td className="px-3 py-1.5 text-right">
                        {row.pass_rate == null
                          ? <span className="text-slate-400">{row.reviewed === 0 ? 'none read' : 'too few'}</span>
                          : `${Math.round(row.pass_rate * 100)}% (${Math.round((row.low ?? 0) * 100)} to ${Math.round((row.high ?? 0) * 100)})`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-[11px] text-slate-400 mt-1 leading-snug">
              Turns that were traced. No rate is shown under 5 judged conversations. These are the conversations you chose to read, not all of them.
            </p>
          </div>
        )}

        {summary.drilldown && summary.drilldown.failed_multi_turn > 0 && (
          <div>
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Failed conversations of more than one turn</h3>
            <div className="rounded border border-slate-200 dark:border-slate-700 px-3 py-2 text-xs space-y-1 leading-relaxed">
              <p>
                {summary.drilldown.failed_multi_turn} in all: first bad turn marked on {summary.drilldown.first_bad_marked},
                {' '}"cannot tell" on {summary.drilldown.cannot_tell},{' '}
                <span className={cn(summary.drilldown.missing_first_bad > 0 && 'font-semibold')}>{summary.drilldown.missing_first_bad} still to do</span>.
                {' '}Kind of failure still to choose: {summary.drilldown.missing_kind}.
              </p>
              {Object.keys(summary.drilldown.kinds).length > 0 && (
                <ul>
                  {Object.entries(summary.drilldown.kinds).map(([k, n]) => (
                    <li key={k}><span className="tabular-nums font-semibold">{n}</span> · {KIND_LABELS[k as FailureKind] ?? k}</li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}

        {summary.criteria && summary.criteria.some((c) => c.checked > 0) && (
          <div>
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Verdicts per criterion</h3>
            <div className="rounded border border-slate-200 dark:border-slate-700 overflow-x-auto">
              <table className="w-full text-xs tabular-nums">
                <thead>
                  <tr className="text-left text-slate-500 border-b border-slate-200 dark:border-slate-700">
                    <th className="px-3 py-1.5 font-medium">Criterion</th>
                    <th className="px-3 py-1.5 font-medium text-right">Passed</th>
                    <th className="px-3 py-1.5 font-medium text-right">Failed</th>
                    <th className="px-3 py-1.5 font-medium text-right">Failed on a passing conversation</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-700">
                  {summary.criteria.map((row) => (
                    <tr key={row.criterion}>
                      <td className="px-3 py-1.5 font-mono">{row.criterion}</td>
                      <td className="px-3 py-1.5 text-right">{row.passed}</td>
                      <td className="px-3 py-1.5 text-right">{row.failed}</td>
                      <td className="px-3 py-1.5 text-right">{row.failed_on_passing}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-[11px] text-slate-400 mt-1 leading-snug">
              These are the labels a judge for each criterion will be tuned and tested on. It needs both passes and fails.
            </p>
          </div>
        )}

        {summary.modes.length > 0 && <CheckCard modes={summary.modes.map((m) => m.mode)} />}

        {summary.sources.length > 0 && (
          <div>
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Coverage by feature</h3>
            <div className="flex flex-wrap gap-2">
              {summary.sources.map((s) => (
                <span key={s.source} className="rounded border border-slate-200 dark:border-slate-700 px-2.5 py-1 text-xs">
                  <span className="font-medium">{s.source}</span>
                  <span className="text-slate-500"> {s.reviewed} of {s.traces}</span>
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded border border-slate-200 dark:border-slate-700 px-3 py-2">
      <div className="text-[11px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className="text-xl font-semibold tabular-nums">{value}</div>
      {sub && <div className="text-[11px] text-slate-400">{sub}</div>}
    </div>
  );
}
