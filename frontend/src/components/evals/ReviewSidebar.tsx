import { AlertTriangle, Check, StickyNote, X } from 'lucide-react';
import { cn, formatTimestamp } from '../../lib/utils';
import { useReviewStore } from '../../stores/reviewStore';
import type { ReviewOrder, ReviewShow } from '../../types';

// What the per-turn code checks store on a turn (evals/turn_checks.py). A flag is a reason to read, not a verdict.
const FLAG_LABEL: Record<string, string> = { tool_failed: 'tool failed', search_empty: 'empty search', search_ungrounded: 'search flagged' };
const FLAG_HELP: Record<string, string> = {
  tool_failed: 'A tool call reported failure',
  search_empty: 'A web search came back with no results',
  search_ungrounded: 'A search query carried a number the model was not given',
};

const select = 'rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1';

/** The queue of the person's own conversations to read, with filters. */
export function ReviewSidebar({ onSelect }: { onSelect?: () => void }) {
  const { queue, summary, show, order, source, mode, sinceDays, selectedId, setFilter, select: open } = useReviewStore();
  const items = queue?.items ?? [];
  return (
    <>
      <div className="p-3 space-y-2 border-b border-slate-200 dark:border-slate-700 text-xs">
        <div className="grid grid-cols-2 gap-2">
          <label className="flex flex-col gap-0.5">
            <span className="text-slate-500">Show</span>
            <select value={show} onChange={(e) => setFilter({ show: e.target.value as ReviewShow })} className={select}>
              <option value="unreviewed">Not reviewed</option>
              <option value="reviewed">Reviewed</option>
              <option value="failed">Failed</option>
              <option value="all">All</option>
            </select>
          </label>
          <label className="flex flex-col gap-0.5">
            <span className="text-slate-500">Feature</span>
            <select value={source} onChange={(e) => setFilter({ source: e.target.value })} className={select}>
              <option value="">Any</option>
              {(summary?.sources ?? []).map((s) => <option key={s.source} value={s.source}>{s.source} ({s.traces})</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-0.5">
            <span className="text-slate-500">From</span>
            <select value={sinceDays} onChange={(e) => setFilter({ sinceDays: Number(e.target.value) })} className={select}>
              <option value={30}>Last 30 days</option>
              <option value={90}>Last 90 days</option>
              <option value={365}>Last year</option>
            </select>
          </label>
          <label className="flex flex-col gap-0.5">
            <span className="text-slate-500">Order</span>
            <select value={order} onChange={(e) => setFilter({ order: e.target.value as ReviewOrder })} className={select}>
              <option value="flagged">Flagged first</option>
              <option value="random">Shuffled</option>
              <option value="recent">Newest first</option>
            </select>
          </label>
        </div>
        {sinceDays > 30 && (
          <p className="text-[11px] text-amber-700 dark:text-amber-300 leading-snug">
            Older conversations ran on older code and prompts. A failure there may already be fixed, so check the date before naming it.
          </p>
        )}
        {mode && (
          <button onClick={() => setFilter({ mode: '' })} className="inline-flex items-center gap-1 rounded-full bg-red-600 text-white px-2.5 py-1">
            {mode} <X size={11} />
          </button>
        )}
        <p className="text-[11px] text-slate-500">
          {queue ? `${queue.total} of ${queue.window_units} conversations (${queue.window_turns} turns) from the last ${sinceDays === 365 ? 'year' : `${sinceDays} days`}` : 'Loading…'}
          {queue && queue.total > items.length ? `, first ${items.length} shown` : ''}
        </p>
      </div>
      <div className="flex-1 overflow-y-auto p-2 space-y-1">
        {queue && items.length === 0 && <p className="text-center text-xs text-slate-500 py-6 px-3">Nothing matches.</p>}
        {items.map((item) => {
          const active = item.id === selectedId;
          const review = item.review;
          return (
            <button
              key={item.id}
              onClick={() => { void open(item.id); onSelect?.(); }}
              className={cn('w-full text-left p-2.5 rounded-lg transition-colors', active ? 'bg-blue-600 text-white' : 'hover:bg-slate-100 dark:hover:bg-slate-800')}
            >
              <div className="flex items-start gap-2">
                <span className="mt-0.5 shrink-0 w-4" aria-label={review ? (review.passed === true ? 'Passed' : review.passed === false ? 'Failed' : 'Note only') : 'Not reviewed'}>
                  {review?.passed === true && <Check size={14} className={active ? '' : 'text-emerald-600'} />}
                  {review?.passed === false && <X size={14} className={active ? '' : 'text-red-600'} />}
                  {review && review.passed === null && <StickyNote size={14} className={active ? '' : 'text-amber-600'} />}
                </span>
                <span className="text-sm line-clamp-2 break-words">{item.title || '(no input recorded)'}</span>
              </div>
              <div className={cn('flex items-center gap-2 text-[11px] mt-1 pl-6', active ? 'opacity-85' : 'text-slate-500 dark:text-slate-400')}>
                <span>{item.source}</span>
                {item.kind === 'conversation' && <span>· {item.turns} {item.turns === 1 ? 'turn' : 'turns'}</span>}
                {item.error && <span className={cn('inline-flex items-center gap-0.5', !active && 'text-red-600 dark:text-red-400')}><AlertTriangle size={11} /> {item.error}</span>}
                {item.tools > 0 && <span>· {item.tools} {item.tools === 1 ? 'tool' : 'tools'}</span>}
                {!!item.auto_flags && !item.flags?.includes('search_ungrounded') && <span className={cn(!active && 'text-amber-700 dark:text-amber-300')} title="A search query carried a number the model was not given">· search flagged</span>}
                {(item.flags ?? []).filter((f) => f !== 'turn_error').map((f) => (
                  <span key={f} className={cn(!active && 'text-amber-700 dark:text-amber-300')} title={FLAG_HELP[f] ?? f}>· {FLAG_LABEL[f] ?? f}</span>
                ))}
                {item.last_at && <span className="ml-auto">{formatTimestamp(new Date(item.last_at + 'Z'))}</span>}
              </div>
              {review && review.failure_modes.length > 0 && (
                <div className={cn('text-[11px] mt-1 pl-6 truncate', active ? 'opacity-85' : 'text-red-700 dark:text-red-300')}>{review.failure_modes.join(' · ')}</div>
              )}
            </button>
          );
        })}
      </div>
    </>
  );
}
