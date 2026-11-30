import { useEffect, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { AlertTriangle, ArrowLeft, Check, Loader2, Pencil, Plus, X } from 'lucide-react';
import { cn, formatTimestamp } from '../../lib/utils';
import { useReviewStore } from '../../stores/reviewStore';
import type { ReviewSummary, ReviewTrace, TraceReview } from '../../types';
import { TraceViewer } from './TraceViewer';
import { fmtMs, fmtUsd } from './treeModel';

/** Trace review: read one real turn, write what went wrong, name it. No model is involved. */
export function ReviewView() {
  const { selectedId, detail, summary, load, select } = useReviewStore();

  useEffect(() => {
    void load();
  }, [load]);

  if (!selectedId) return <SummaryPanel summary={summary} />;
  if (!detail) {
    return <div className="flex-1 flex items-center justify-center"><Loader2 className="animate-spin text-slate-400" /></div>;
  }
  return (
    <div className="flex-1 min-h-0 flex flex-col lg:flex-row">
      <div className="flex-1 min-w-0 min-h-0 overflow-y-auto">
        <button onClick={() => select(null)} className="m-3 mb-0 inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-800 dark:hover:text-slate-200">
          <ArrowLeft size={13} /> Failure modes
        </button>
        <Turn detail={detail} />
      </div>
      <div className="lg:w-96 shrink-0 border-t lg:border-t-0 lg:border-l border-slate-200 dark:border-slate-700 overflow-y-auto">
        <ReviewForm key={detail.id} review={detail.review} known={(summary?.modes ?? []).map((m) => m.mode)} />
      </div>
    </div>
  );
}

function Turn({ detail }: { detail: ReviewTrace }) {
  const { trace } = detail;
  const tools = trace.tool_calls ?? [];
  const retrievals = trace.retrievals ?? [];
  return (
    <div className="p-3 space-y-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
        <span className="rounded bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 font-medium text-slate-700 dark:text-slate-200">{detail.source}</span>
        {detail.created_at && <span>{formatTimestamp(new Date(detail.created_at + 'Z'))}</span>}
        <span>{fmtMs(trace.total_ms)}</span>
        <span>{fmtUsd(trace.usage?.cost_usd)}</span>
        <span>{tools.length} tool {tools.length === 1 ? 'call' : 'calls'}</span>
      </div>
      {trace.error && (
        <div className="flex items-start gap-2 rounded border border-red-300 dark:border-red-800 bg-red-50 dark:bg-red-950/40 px-3 py-2 text-xs text-red-800 dark:text-red-200">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" />
          <span>The turn ended with an error: <span className="font-mono">{trace.error}</span></span>
        </div>
      )}
      <Block title="Asked">
        <p className="whitespace-pre-wrap">{trace.user_input || <span className="text-slate-400">(nothing recorded)</span>}</p>
      </Block>
      <Block title="Answered">
        {trace.response ? (
          <div className="prose prose-sm dark:prose-invert max-w-none">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{trace.response}</ReactMarkdown>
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
      {retrievals.length > 0 && (
        <Block title="Looked up">
          <div className="space-y-1">
            {retrievals.map((r, i) => (
              <details key={i} className="rounded border border-slate-200 dark:border-slate-700">
                <summary className="cursor-pointer px-2 py-1.5 text-xs flex items-center gap-2">
                  <span className="font-mono font-medium">{r.source}</span>
                  <span className="text-slate-500 truncate">{r.query}</span>
                  <span className="ml-auto text-slate-400 shrink-0">{r.hits.length} found</span>
                </summary>
                <ul className="text-[11px] leading-4 p-2 space-y-1 max-h-64 overflow-auto">
                  {r.hits.length === 0 && <li className="text-slate-400">Nothing found.</li>}
                  {r.hits.map((hit, j) => (
                    <li key={j} className={cn('whitespace-pre-wrap break-words', hit.used_in_prompt === false && 'text-slate-400')}>
                      {hit.content ?? JSON.stringify(hit)}
                    </li>
                  ))}
                </ul>
              </details>
            ))}
          </div>
        </Block>
      )}
      <details className="rounded border border-slate-200 dark:border-slate-700">
        <summary className="cursor-pointer px-2 py-1.5 text-xs font-semibold text-slate-600 dark:text-slate-300">Full trace: steps, model calls, timing</summary>
        <div className="h-[640px] border-t border-slate-200 dark:border-slate-700">
          <TraceViewer turns={[{ user: trace.user_input, response: trace.response, trace }]} />
        </div>
      </details>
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

function ReviewForm({ review, known }: { review: TraceReview | null; known: string[] }) {
  const { save, saving, error } = useReviewStore();
  const [passed, setPassed] = useState<boolean | null>(review?.passed ?? null);
  const [note, setNote] = useState(review?.note ?? '');
  const [modes, setModes] = useState<string[]>(review?.failure_modes ?? []);
  const [draft, setDraft] = useState('');
  const [saved, setSaved] = useState(false);

  const clean = (name: string) => name.toLowerCase().split(/\s+/).filter(Boolean).join(' ').slice(0, 60);
  const toggle = (name: string) => {
    const mode = clean(name);
    if (!mode) return;
    setSaved(false);
    setModes((cur) => (cur.includes(mode) ? cur.filter((m) => m !== mode) : [...cur, mode].slice(0, 8)));
    if (passed === true) setPassed(false); // naming a failure mode means the turn failed
  };
  const addDraft = () => {
    if (!clean(draft)) return;
    if (!modes.includes(clean(draft))) toggle(draft);
    setDraft('');
  };
  const submit = async (thenNext: boolean) => {
    const pending = clean(draft);
    const all = pending && !modes.includes(pending) ? [...modes, pending] : modes;
    const ok = await save({ passed, note, failure_modes: passed === true ? [] : all }, thenNext);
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
          placeholder="In your own words: what went wrong, or why this is fine. Write this before picking a name."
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
            onClick={() => { setPassed(passed === false ? null : false); setSaved(false); }}
            className={cn('rounded border px-3 py-2 font-medium inline-flex items-center justify-center gap-1.5',
              passed === false ? 'border-red-600 bg-red-600 text-white' : 'border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-800')}
          >
            <X size={15} /> Fail
          </button>
        </div>
      </div>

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
        {saved ? 'Saved. ' : ''}Ctrl or ⌘ + Enter saves and opens the next unreviewed turn. Saving with everything empty removes the review.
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
            Read your own real turns, write what went wrong, and give each failure a short name. The counts below
            then say which failures are worth an evaluator or a fix. Nothing here calls a model.
          </p>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          <Tile label="Reviewed" value={`${summary.reviewed}`} sub={`of ${traces} traced turns`} />
          <Tile label="Passed" value={`${summary.passed}`} />
          <Tile label="Failed" value={`${summary.failed}`} sub={summary.failed_without_mode ? `${summary.failed_without_mode} not yet named` : undefined} />
          <Tile label="Note only" value={`${summary.undecided}`} sub="no verdict yet" />
        </div>

        {summary.reviewed === 0 ? (
          <p className="rounded border border-dashed border-slate-300 dark:border-slate-600 p-4 text-slate-500">
            Nothing reviewed yet. Pick a turn from the list to start. The list is in a fixed shuffled order, so reading
            from the top samples across the last 30 days and not only the newest turns.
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
                        title="List the turns with this failure mode"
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
              The percentage is the share of failed turns that carry the name; a turn can carry several. Renaming onto
              an existing name merges the two.
            </p>
          </div>
        )}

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
