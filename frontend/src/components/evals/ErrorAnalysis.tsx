import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Check, ExternalLink, Loader2, Pin, Trash2, X } from 'lucide-react';
import { cn } from '../../lib/utils';
import { api } from '../../lib/api';
import { roundStartInstant, useReviewStore } from '../../stores/reviewStore';
import type { FailureMode, NoteClusters, ReviewNote, ReviewNotes, ReviewQueueItem, ReviewStep } from '../../types';

/**
 * Error analysis in three passes over the same traces:
 *   1. Table  - read each trace and write what felt wrong (no categories yet).
 *   2. Group  - sort the notes into failure modes, each with a definition and examples.
 *   3. Recode - mark every trace yes or no for every mode, and read off how often each occurs.
 * "Read" is the one-conversation-at-a-time screen that was here before.
 */

const STEPS: { step: ReviewStep; label: string; hint: string }[] = [
  { step: 'read', label: 'Read', hint: 'One conversation at a time, with the full trace' },
  { step: 'table', label: '1 · Note', hint: 'Open coding: write what felt wrong, one row per conversation' },
  { step: 'group', label: '2 · Group', hint: 'Axial coding: sort the notes into failure modes' },
  { step: 'recode', label: '3 · Count', hint: 'Mark every trace per failure mode and see how often each occurs' },
];

export function StepTabs() {
  const { step, setStep, roundStart, setRoundStart } = useReviewStore();
  return (
    <div className="shrink-0 flex items-end gap-3 border-b border-slate-200 dark:border-slate-700 px-3 pt-2">
    <div role="tablist" aria-label="Error analysis step" className="flex gap-1">
      {STEPS.map((s) => (
        <button
          key={s.step}
          role="tab"
          aria-selected={step === s.step}
          title={s.hint}
          onClick={() => setStep(s.step)}
          className={cn('px-3 py-1.5 text-xs rounded-t border-b-2 -mb-px', step === s.step
            ? 'border-blue-600 text-blue-700 dark:text-blue-300 font-semibold'
            : 'border-transparent text-slate-500 hover:text-slate-800 dark:hover:text-slate-200')}
        >
          {s.label}
        </button>
      ))}
    </div>
      {step !== 'read' && (
        <label
          className="ml-auto mb-1 flex items-center gap-1.5 text-xs text-slate-500"
          title="One round of analysis: steps 1 to 3 only use reviews you first saved from this day on. Earlier reviews stay stored and are left out."
        >
          Reviewed since
          <input
            type="date"
            aria-label="Reviewed since"
            value={roundStart}
            onChange={(e) => setRoundStart(e.target.value)}
            className={input}
          />
          {roundStart && <button className={button} onClick={() => setRoundStart('')}>All</button>}
        </label>
      )}
    </div>
  );
}

/** What the steps say when the round's start date leaves earlier reviews out. */
function Hidden({ count }: { count: number | undefined }) {
  return count ? <span className="text-slate-400"> · {count} earlier {count === 1 ? 'review' : 'reviews'} left out</span> : null;
}

const pct = (share: number | null) => (share === null ? '–' : `${Math.round(share * 100)}%`);
const input = 'rounded border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1 text-xs';
const button = 'rounded border border-slate-300 dark:border-slate-600 px-2 py-1 text-xs hover:bg-slate-50 dark:hover:bg-slate-800 disabled:opacity-40 disabled:hover:bg-transparent';
const th = 'text-left text-[11px] font-semibold uppercase tracking-wide text-slate-500 px-2 py-1.5 bg-slate-50 dark:bg-slate-900 sticky top-0 z-10';

function Guide({ children }: { children: React.ReactNode }) {
  return <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed max-w-4xl">{children}</p>;
}

// ---------------------------------------------------------------------------------------------
// 1. Open coding: one row per conversation
// ---------------------------------------------------------------------------------------------

const MIN_FAILURES = 20; // the usual floor before the notes are worth grouping

export function OpenCodingTable() {
  const { queue, summary, select, error } = useReviewStore();
  const items = queue?.items ?? [];
  // Counted from this round's reviews; `summary` changes after every save, which reads them again.
  const { data: round } = useNotes(summary);
  const read = round ? round.notes.length : null;
  const failed = round ? round.notes.filter((n) => n.passed === false).length : 0;
  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <div className="shrink-0 p-3 space-y-1.5">
        <Guide>
          Read each conversation as the person who asked. Write the <b>first</b> thing that felt wrong, in a phrase a teammate could follow without opening the trace,
          and say whether the result was acceptable. Don&apos;t name categories or work out causes yet: that is the next step. The list on the left picks which conversations appear here.
        </Guide>
        <p className="text-xs text-slate-500">
          {read !== null ? `${read} read · ${failed} not acceptable` : 'Loading…'}
          <Hidden count={round?.hidden} />
          {read !== null && (failed < MIN_FAILURES
            ? ` · keep going until at least ${MIN_FAILURES} are not acceptable and new ones stop surprising you`
            : ' · enough to group, once new ones stop surprising you')}
        </p>
        {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
      </div>
      <div className="flex-1 min-h-0 overflow-auto border-t border-slate-200 dark:border-slate-700">
        {!queue ? (
          <div className="p-6 flex justify-center"><Loader2 className="animate-spin text-slate-400" /></div>
        ) : items.length === 0 ? (
          <p className="p-6 text-center text-sm text-slate-500">Nothing matches the filters on the left.</p>
        ) : (
          <table className="w-full text-xs border-collapse">
            <thead>
              <tr>
                <th className={cn(th, 'w-[20%]')}>Asked</th>
                <th className={cn(th, 'w-[14%]')}>Did</th>
                <th className={cn(th, 'w-[24%]')}>Answered</th>
                <th className={cn(th, 'w-[28%]')}>What felt wrong</th>
                <th className={cn(th, 'w-[14%]')}>Acceptable?</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => <OpenCodingRow key={item.id} item={item} onOpen={() => void select(item.id)} />)}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

function OpenCodingRow({ item, onOpen }: { item: ReviewQueueItem; onOpen: () => void }) {
  const saveFor = useReviewStore((s) => s.saveFor);
  const review = item.review;
  const [note, setNote] = useState(review?.note ?? '');
  const [state, setState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const steps = item.steps ?? [];

  // Saves for one row run one after another: leaving the note box and clicking a verdict
  // happen together, and the second must build on what the first saved.
  const pending = useRef<Promise<void>>(Promise.resolve());
  const latest = () => useReviewStore.getState().queue?.items.find((i) => i.id === item.id)?.review ?? null;
  const save = (change: { passed?: boolean | null; flip?: boolean }, text: string) => {
    pending.current = pending.current.then(async () => {
      const saved = latest();
      const passed = change.flip !== undefined ? (saved?.passed === change.flip ? null : change.flip) : saved?.passed ?? null;
      if (passed === (saved?.passed ?? null) && text.trim() === (saved?.note ?? '')) return;
      setState('saving');
      const out = await saveFor(item.id, {
        passed, note: text,
        failure_modes: passed === true ? [] : saved?.failure_modes ?? [], // an acceptable result carries no failure
        first_bad_trace_id: passed === false ? saved?.first_bad_trace_id ?? null : null,
      });
      setState(out === undefined ? 'error' : 'saved');
    });
  };
  const verdict = (value: boolean) => save({ flip: value }, note);

  return (
    <tr className="align-top border-b border-slate-200 dark:border-slate-700">
      <td className="px-2 py-2">
        <p className="line-clamp-5 break-words whitespace-pre-wrap">{item.title || '(no input recorded)'}</p>
        <p className="mt-1 text-[11px] text-slate-500">
          {item.source}{item.kind === 'conversation' ? ` · ${item.turns} ${item.turns === 1 ? 'turn' : 'turns'}` : ''}
          <button onClick={onOpen} className="ml-2 inline-flex items-center gap-0.5 text-blue-700 dark:text-blue-300 hover:underline">
            full trace <ExternalLink size={10} />
          </button>
        </p>
      </td>
      <td className="px-2 py-2">
        {steps.length === 0 ? <span className="text-slate-400">no tools</span> : (
          <ol className="flex flex-wrap gap-1">
            {steps.map((s, i) => (
              <li key={i} className={cn('rounded px-1.5 py-0.5 font-mono text-[10px]', s.ok ? 'bg-slate-100 dark:bg-slate-800' : 'bg-red-100 dark:bg-red-950 text-red-800 dark:text-red-200')}
                title={s.ok ? undefined : 'This call failed'}>
                {s.tool}{s.ok ? '' : ' ✗'}
              </li>
            ))}
          </ol>
        )}
        {item.error && <p className="mt-1 inline-flex items-center gap-1 text-red-700 dark:text-red-300"><AlertTriangle size={11} /> {item.error}</p>}
        {(item.flags ?? []).length > 0 && <p className="mt-1 text-[11px] text-amber-700 dark:text-amber-300">flagged: {(item.flags ?? []).join(', ')}</p>}
      </td>
      <td className="px-2 py-2"><p className="line-clamp-6 break-words whitespace-pre-wrap text-slate-700 dark:text-slate-200">{item.answer || <span className="text-slate-400">(nothing)</span>}</p></td>
      <td className="px-2 py-2">
        <textarea
          value={note}
          onChange={(e) => { setNote(e.target.value); setState('idle'); }}
          onBlur={() => save({}, note)}
          rows={3}
          maxLength={4000}
          aria-label="What felt wrong"
          placeholder="e.g. dropped the pet filter; listings and email silently miss it"
          className={cn(input, 'w-full resize-y leading-snug')}
        />
        <p className="h-3 text-[10px] text-slate-400">{state === 'saving' ? 'Saving…' : state === 'saved' ? 'Saved' : state === 'error' ? 'Not saved' : ''}</p>
      </td>
      <td className="px-2 py-2">
        <div className="flex gap-1">
          <button aria-pressed={review?.passed === true} onClick={() => verdict(true)}
            className={cn('inline-flex items-center gap-1 rounded border px-2 py-1', review?.passed === true ? 'border-emerald-600 bg-emerald-600 text-white' : 'border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-800')}>
            <Check size={12} /> Yes
          </button>
          <button aria-pressed={review?.passed === false} onClick={() => verdict(false)}
            className={cn('inline-flex items-center gap-1 rounded border px-2 py-1', review?.passed === false ? 'border-red-600 bg-red-600 text-white' : 'border-slate-300 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-800')}>
            <X size={12} /> No
          </button>
        </div>
        {review && review.passed === null && <p className="mt-1 text-[11px] text-amber-700 dark:text-amber-300">Pick one, even if it is close.</p>}
      </td>
    </tr>
  );
}

// ---------------------------------------------------------------------------------------------
// Shared: all notes and all failure modes
// ---------------------------------------------------------------------------------------------

/** This round's notes and modes. They are read again when the round's start date or `refresh` changes. */
function useNotes(refresh?: unknown) {
  const since = roundStartInstant(useReviewStore((s) => s.roundStart));
  const [data, setData] = useState<ReviewNotes | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(async () => {
    try {
      setData(await api.evals.reviewNotes(since));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [since]);
  useEffect(() => {
    let live = true;
    api.evals.reviewNotes(since)
      .then((notes) => { if (live) setData(notes); })
      .catch((e) => { if (live) setError(e instanceof Error ? e.message : String(e)); });
    return () => { live = false; };
  }, [since, refresh]);
  /** Run a change, then read everything again; a failure is shown, not thrown. */
  const run = useCallback(async (change: () => Promise<unknown>) => {
    try {
      await change();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    await reload();
  }, [reload]);
  return { data, error, run };
}

// ---------------------------------------------------------------------------------------------
// 2. Axial coding: sort the notes into failure modes
// ---------------------------------------------------------------------------------------------

// Okabe-Ito: eight hues that stay apart for the common kinds of colour blindness. Groups past
// the eighth share grey; the list beside the plot always names the group in text.
const PALETTE = ['#0072B2', '#E69F00', '#009E73', '#CC79A7', '#56B4E9', '#D55E00', '#7B61B0', '#B8A800'];
const GREY = '#94a3b8';
const colour = (i: number | undefined) => (i === undefined || i < 0 ? GREY : PALETTE[i] ?? GREY);

export function GroupingBoard() {
  const { data, error, run } = useNotes();
  const select = useReviewStore((s) => s.select);
  const [clusters, setClusters] = useState<NoteClusters | null>(null);
  const [k, setK] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [clusterError, setClusterError] = useState<string | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [hover, setHover] = useState<string | null>(null);
  const [arrange, setArrange] = useState<'cluster' | 'mode'>('mode');
  const [newMode, setNewMode] = useState('');

  const failures = useMemo(() => (data?.notes ?? []).filter((n) => n.passed !== true && n.note.trim()), [data]);
  const byId = useMemo(() => new Map((data?.notes ?? []).map((n) => [n.id, n])), [data]);
  const clusterOf = useMemo(() => new Map((clusters?.points ?? []).map((p) => [p.id, p.cluster])), [clusters]);
  const modes = useMemo(() => data?.modes ?? [], [data]);
  const modeIndex = useMemo(() => new Map(modes.map((m, i) => [m.mode, i])), [modes]);

  const group = async (wanted: number | null) => {
    setBusy(true);
    setClusterError(null);
    try {
      setClusters(await api.evals.clusterNotes({ k: wanted, since: roundStartInstant(useReviewStore.getState().roundStart) }));
      setArrange('cluster');
    } catch (e) {
      setClusterError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const toggle = (id: string) => setPicked((old) => { const next = new Set(old); if (next.has(id)) next.delete(id); else next.add(id); return next; });
  const pickAll = (ids: string[]) => setPicked((old) => (ids.every((id) => old.has(id)) ? new Set([...old].filter((id) => !ids.includes(id))) : new Set([...old, ...ids])));
  const ids = [...picked];
  const assign = (mode: string, present = true) => run(() => api.evals.assignFailureMode({ mode, unit_ids: ids, present })).then(() => setPicked(new Set()));

  // the notes, in sections: by similarity group, or by the failure mode they carry
  const sections = useMemo(() => {
    if (arrange === 'cluster' && clusters && clusters.points.length) {
      return clusters.clusters.map((c) => ({
        key: `c${c.cluster}`, title: `Group ${c.cluster + 1}`, colour: colour(c.cluster), typical: new Set(c.representatives),
        notes: failures.filter((n) => clusterOf.get(n.id) === c.cluster),
      })).concat([{ key: 'rest', title: 'Written since grouping', colour: GREY, typical: new Set<string>(),
        notes: failures.filter((n) => !clusterOf.has(n.id)) }]).filter((s) => s.notes.length);
    }
    const none = failures.filter((n) => n.failure_modes.length === 0);
    return [{ key: 'none', title: 'No failure mode yet', colour: GREY, typical: new Set<string>(), notes: none },
      ...modes.map((m, i) => ({ key: m.mode, title: m.mode, colour: colour(i), typical: new Set(m.examples),
        notes: failures.filter((n) => n.failure_modes.includes(m.mode)) }))].filter((s) => s.notes.length);
  }, [arrange, clusters, clusterOf, failures, modes]);

  if (!data) return <div className="flex-1 flex items-center justify-center">{error ? <p className="text-sm text-red-600">{error}</p> : <Loader2 className="animate-spin text-slate-400" />}</div>;

  const pointColour = (id: string) => (arrange === 'cluster' ? colour(clusterOf.get(id)) : colour(modeIndex.get(byId.get(id)?.failure_modes[0] ?? '')));
  const hovered = hover ? byId.get(hover) : null;

  return (
    <div className="flex-1 min-h-0 flex flex-col lg:flex-row">
      <div className="flex-1 min-w-0 min-h-0 overflow-y-auto p-3 space-y-3">
        <Guide>
          Sort your notes into failure modes. Put two notes together when they share a <b>cause and a fix</b>, not when they merely sound alike, and split a mode that mixes two causes.
          Grouping by similarity is a starting arrangement: it compares the wording of your notes, so it can put one topic together across different failures. You decide every label.
        </Guide>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <button className={cn(button, 'bg-blue-600 border-blue-600 text-white hover:bg-blue-700 dark:hover:bg-blue-700')} disabled={busy || failures.length < 4} onClick={() => void group(k)}>
            {busy ? 'Grouping…' : clusters ? 'Group again' : 'Group by similarity'}
          </button>
          <label className="inline-flex items-center gap-1">Groups
            <select className={input} value={k ?? ''} onChange={(e) => setK(e.target.value ? Number(e.target.value) : null)}>
              <option value="">best fit</option>
              {[2, 3, 4, 5, 6, 7, 8].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <label className="inline-flex items-center gap-1">Arrange by
            <select className={input} value={arrange} onChange={(e) => setArrange(e.target.value as 'cluster' | 'mode')}>
              <option value="mode">failure mode</option>
              <option value="cluster" disabled={!clusters}>similarity group</option>
            </select>
          </label>
          <span className="text-slate-500">{failures.length} notes on results that were not acceptable<Hidden count={data?.hidden} /></span>
        </div>
        {failures.length < 4 && <p className="text-xs text-slate-500">Grouping needs at least 4 notes. Write more in step 1 first.</p>}
        {clusterError && <p className="text-xs text-red-600 dark:text-red-400">{clusterError}</p>}
        {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
        {clusters && clusters.points.length > 0 && (
          <>
            <p className={cn('text-xs', clusters.weak ? 'text-amber-700 dark:text-amber-300' : 'text-slate-500')}>
              {clusters.k} groups, separation {clusters.silhouette} (1 is clean, 0 is overlapping).
              {clusters.weak ? ' These groups barely separate: treat them as a rough sort at most.' : ''}
              {clusters.embedded > 0 ? ` ${clusters.embedded} ${clusters.embedded === 1 ? 'note was' : 'notes were'} sent to the embedding model.` : ' Nothing new was sent to the embedding model.'}
            </p>
            <figure className="relative rounded border border-slate-200 dark:border-slate-700">
              <svg viewBox="-1.15 -1.15 2.3 2.3" className="w-full h-72" role="img" aria-label="Your notes placed by how alike they read; the list below has the same notes as text">
                {clusters.points.map((p) => {
                  const on = picked.has(p.id);
                  return (
                    <circle key={p.id} cx={p.x} cy={-p.y} r={on || hover === p.id ? 0.05 : 0.035} fill={pointColour(p.id)}
                      stroke={on ? 'currentColor' : 'white'} strokeWidth={on ? 0.016 : 0.008} className="cursor-pointer text-slate-900 dark:text-white"
                      onMouseEnter={() => setHover(p.id)} onMouseLeave={() => setHover(null)} onClick={() => toggle(p.id)}>
                      <title>{byId.get(p.id)?.note}</title>
                    </circle>
                  );
                })}
              </svg>
              <figcaption className="min-h-[3.25rem] border-t border-slate-200 dark:border-slate-700 px-3 py-1.5 text-xs">
                {hovered ? (
                  <>
                    <span className="font-medium">{hovered.note}</span>
                    <span className="block text-slate-500 truncate">
                      {clusterOf.has(hovered.id) ? `Group ${(clusterOf.get(hovered.id) ?? 0) + 1} · ` : ''}{hovered.failure_modes.join(', ') || 'no failure mode yet'} · asked: {hovered.title}
                    </span>
                  </>
                ) : <span className="text-slate-500">Point at a dot to read the note. Click to select it. Dots close together read alike; the two axes have no meaning of their own.</span>}
              </figcaption>
            </figure>
          </>
        )}
        {sections.map((section) => (
          <section key={section.key}>
            <h3 className="flex items-center gap-2 text-xs font-semibold mb-1">
              <span className="inline-block w-2.5 h-2.5 rounded-full" style={{ background: section.colour }} />
              {section.title} <span className="font-normal text-slate-500">{section.notes.length}</span>
              <button className="font-normal text-blue-700 dark:text-blue-300 hover:underline" onClick={() => pickAll(section.notes.map((n) => n.id))}>
                {section.notes.every((n) => picked.has(n.id)) ? 'clear' : 'select all'}
              </button>
            </h3>
            <ul className="rounded border border-slate-200 dark:border-slate-700 divide-y divide-slate-200 dark:divide-slate-700">
              {section.notes.map((n) => (
                <NoteRow key={n.id} note={n} checked={picked.has(n.id)} typical={section.typical.has(n.id)} lit={hover === n.id}
                  onToggle={() => toggle(n.id)} onHover={setHover} onOpen={() => void select(n.id)} />
              ))}
            </ul>
          </section>
        ))}
      </div>

      <aside className="lg:w-96 shrink-0 border-t lg:border-t-0 lg:border-l border-slate-200 dark:border-slate-700 overflow-y-auto p-3 space-y-3">
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Failure modes</h3>
          <form className="flex gap-1.5" onSubmit={(e) => {
            e.preventDefault();
            const name = newMode.trim();
            if (!name) return;
            setNewMode('');
            void run(async () => {
              await api.evals.defineFailureMode(name, { definition: '', examples: [] });
              if (ids.length) await api.evals.assignFailureMode({ mode: name, unit_ids: ids, present: true });
            }).then(() => setPicked(new Set()));
          }}>
            <input className={cn(input, 'flex-1 min-w-0')} value={newMode} onChange={(e) => setNewMode(e.target.value)} maxLength={60} placeholder="New failure mode, e.g. missing constraint" aria-label="New failure mode" />
            <button className={button} disabled={!newMode.trim()}>{ids.length ? `Add with ${ids.length}` : 'Add'}</button>
          </form>
          <p className="mt-1 text-[11px] text-slate-500">{ids.length ? `${ids.length} selected. Add them to a mode below, or name a new one.` : 'Select notes on the left to put them in a mode.'}</p>
        </div>
        {modes.length === 0 && <p className="text-xs text-slate-500">None yet. Name the first one when several notes describe the same failure.</p>}
        {modes.map((m, i) => (
          <ModeCard key={m.mode} mode={m} colour={colour(i)} picked={ids} titles={byId} others={modes.filter((o) => o.mode !== m.mode).map((o) => o.mode)}
            onAdd={() => assign(m.mode)} onRemove={() => assign(m.mode, false)}
            onShow={() => { setArrange('mode'); setPicked(new Set(failures.filter((n) => n.failure_modes.includes(m.mode)).map((n) => n.id))); }}
            onDefine={(definition, examples) => run(() => api.evals.defineFailureMode(m.mode, { definition, examples }))}
            onRename={(name) => run(() => api.evals.renameFailureMode(m.mode, name))}
            onMoveTo={(name) => run(() => api.evals.assignFailureMode({ mode: name, unit_ids: ids, present: true, replaces: m.mode })).then(() => setPicked(new Set()))}
            onDelete={() => run(() => api.evals.deleteFailureMode(m.mode))} />
        ))}
      </aside>
    </div>
  );
}

function NoteRow({ note, checked, typical, lit, onToggle, onHover, onOpen }: {
  note: ReviewNote; checked: boolean; typical: boolean; lit: boolean; onToggle: () => void; onHover: (id: string | null) => void; onOpen: () => void;
}) {
  return (
    <li className={cn('flex items-start gap-2 px-2 py-1.5 text-xs', lit && 'bg-blue-50 dark:bg-blue-950/40')} onMouseEnter={() => onHover(note.id)} onMouseLeave={() => onHover(null)}>
      <input type="checkbox" checked={checked} onChange={onToggle} className="mt-0.5" aria-label={`Select: ${note.note}`} />
      <div className="min-w-0 flex-1">
        <p className="break-words">{note.note} {typical && <span className="ml-1 rounded bg-slate-100 dark:bg-slate-800 px-1 text-[10px] text-slate-500">typical</span>}</p>
        <p className="text-[11px] text-slate-500 truncate">
          {note.passed === null && <span className="text-amber-700 dark:text-amber-300">no verdict · </span>}
          {note.source} · {note.title}
        </p>
        {note.failure_modes.length > 0 && <p className="text-[11px] text-red-700 dark:text-red-300 truncate">{note.failure_modes.join(' · ')}</p>}
      </div>
      <button onClick={onOpen} title="Open the full trace" className="text-slate-400 hover:text-blue-700"><ExternalLink size={12} /></button>
    </li>
  );
}

function ModeCard({ mode, colour: dot, picked, titles, others, onAdd, onRemove, onShow, onDefine, onRename, onMoveTo, onDelete }: {
  mode: FailureMode; colour: string; picked: string[]; titles: Map<string, ReviewNote>; others: string[];
  onAdd: () => void; onRemove: () => void; onShow: () => void; onDefine: (definition: string, examples: string[]) => void;
  onRename: (name: string) => void; onMoveTo: (name: string) => void; onDelete: () => void;
}) {
  const [definition, setDefinition] = useState(mode.definition);
  const [name, setName] = useState<string | null>(null);
  const [split, setSplit] = useState<string | null>(null);
  const merging = name !== null && others.includes(name.trim().toLowerCase());
  return (
    <div className="rounded border border-slate-200 dark:border-slate-700 p-2 space-y-1.5 text-xs">
      <div className="flex items-center gap-2">
        <span className="inline-block w-2.5 h-2.5 rounded-full shrink-0" style={{ background: dot }} />
        <button onClick={onShow} className="font-semibold text-left truncate hover:underline" title="Select the notes in this mode">{mode.mode}</button>
        <span className="ml-auto shrink-0 text-slate-500 tabular-nums" title="Share of everything you have read">{mode.count} · {pct(mode.share_of_reviewed)}</span>
      </div>
      <textarea value={definition} onChange={(e) => setDefinition(e.target.value)} onBlur={() => { if (definition.trim() !== mode.definition) onDefine(definition, mode.examples); }}
        rows={2} maxLength={500} aria-label={`Definition of ${mode.mode}`} placeholder="One line: what counts as this failure, and what does not"
        className={cn(input, 'w-full resize-y leading-snug', !mode.definition && 'border-amber-400 dark:border-amber-600')} />
      {mode.examples.length > 0 && (
        <ul className="space-y-0.5">
          {mode.examples.map((id) => (
            <li key={id} className="flex items-start gap-1 text-[11px] text-slate-600 dark:text-slate-300">
              <Pin size={10} className="mt-0.5 shrink-0" />
              <span className="flex-1 min-w-0 break-words">{titles.get(id)?.note || titles.get(id)?.title || id}</span>
              <button aria-label="Unpin example" onClick={() => onDefine(definition, mode.examples.filter((e) => e !== id))} className="text-slate-400 hover:text-red-600"><X size={11} /></button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap gap-1">
        <button className={button} disabled={!picked.length} onClick={onAdd}>Add selected</button>
        <button className={button} disabled={!picked.length} onClick={onRemove}>Remove selected</button>
        <button className={button} disabled={!picked.length || mode.examples.length >= 5} title="Keep the selected notes as reference examples of this mode"
          onClick={() => onDefine(definition, [...new Set([...mode.examples, ...picked])].slice(0, 5))}>Pin as example</button>
        <button className={button} disabled={!picked.length} onClick={() => setSplit('')} title="Move the selected notes out of this mode into another: how a mode is split">Split off</button>
        <button className={button} onClick={() => setName(mode.mode)}>Rename or merge</button>
        <button className={cn(button, 'text-red-700 dark:text-red-300')} title="Delete this mode. The notes and verdicts stay."
          onClick={() => { if (window.confirm(`Delete "${mode.mode}"? ${mode.count} ${mode.count === 1 ? 'note loses' : 'notes lose'} this label; the notes themselves stay.`)) onDelete(); }}>
          <Trash2 size={11} />
        </button>
      </div>
      {name !== null && (
        <form className="flex gap-1.5" onSubmit={(e) => { e.preventDefault(); if (name.trim() && name.trim() !== mode.mode) onRename(name); setName(null); }}>
          <input autoFocus className={cn(input, 'flex-1 min-w-0')} value={name} onChange={(e) => setName(e.target.value)} maxLength={60} list={`modes-${mode.mode}`} aria-label={`New name for ${mode.mode}`} />
          <datalist id={`modes-${mode.mode}`}>{others.map((o) => <option key={o} value={o} />)}</datalist>
          <button className={button}>{merging ? 'Merge' : 'Rename'}</button>
          <button type="button" className="text-slate-500" onClick={() => setName(null)}>Cancel</button>
        </form>
      )}
      {split !== null && (
        <form className="flex gap-1.5" onSubmit={(e) => { e.preventDefault(); if (split.trim()) onMoveTo(split); setSplit(null); }}>
          <input autoFocus className={cn(input, 'flex-1 min-w-0')} value={split} onChange={(e) => setSplit(e.target.value)} maxLength={60} list={`split-${mode.mode}`} placeholder="Move selected to…" aria-label="Mode to move the selected notes to" />
          <datalist id={`split-${mode.mode}`}>{others.map((o) => <option key={o} value={o} />)}</datalist>
          <button className={button}>Move {picked.length}</button>
          <button type="button" className="text-slate-500" onClick={() => setSplit(null)}>Cancel</button>
        </form>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------------------------
// 3. Recode: every trace against every failure mode
// ---------------------------------------------------------------------------------------------

export function RecodeGrid() {
  const { data, error, run } = useNotes();
  const select = useReviewStore((s) => s.select);
  const [source, setSource] = useState('');
  if (!data) return <div className="flex-1 flex items-center justify-center">{error ? <p className="text-sm text-red-600">{error}</p> : <Loader2 className="animate-spin text-slate-400" />}</div>;

  const sources = [...new Set(data.notes.map((n) => n.source))].sort();
  const notes = data.notes.filter((n) => !source || n.source === source);
  const failed = notes.filter((n) => n.passed === false).length;
  const count = (mode: string) => notes.filter((n) => n.failure_modes.includes(mode)).length;
  const unnamed = notes.filter((n) => n.passed === false && n.failure_modes.length === 0).length;
  const undefinedModes = data.modes.filter((m) => !m.definition).length;

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      <div className="shrink-0 p-3 space-y-1.5">
        <Guide>
          Go back over every trace you read and tick each failure mode that applies, comparing your note with the definitions (point at a column heading to read one).
          A trace can carry more than one. The bottom rows are how often each mode occurs: that is the priority list for fixes and evaluators. If a note fits no column, the list of modes needs another round in step 2.
        </Guide>
        <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500">
          <label className="inline-flex items-center gap-1 text-slate-700 dark:text-slate-200">Feature
            <select className={input} value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="">all</option>
              {sources.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
          <span>{notes.length} read · {failed} not acceptable<Hidden count={data?.hidden} /></span>
          {unnamed > 0 && <span className="text-amber-700 dark:text-amber-300">{unnamed} not acceptable with no mode ticked</span>}
          {undefinedModes > 0 && <span className="text-amber-700 dark:text-amber-300">{undefinedModes} {undefinedModes === 1 ? 'mode has' : 'modes have'} no definition</span>}
        </div>
        {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
      </div>
      <div className="flex-1 min-h-0 overflow-auto border-t border-slate-200 dark:border-slate-700">
        {data.modes.length === 0 ? (
          <p className="p-6 text-center text-sm text-slate-500">No failure modes yet. Name them in step 2, then come back to count.</p>
        ) : (
          <table className="text-xs border-collapse min-w-full">
            <thead>
              <tr>
                <th className={cn(th, 'min-w-[22rem]')}>Your note</th>
                <th className={th}>OK?</th>
                {data.modes.map((m) => (
                  <th key={m.mode} className={cn(th, 'max-w-[9rem] normal-case tracking-normal align-bottom')} title={m.definition || 'No definition yet: write one in step 2'}>
                    <span className={cn('block break-words', !m.definition && 'text-amber-700 dark:text-amber-300')}>{m.mode}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {notes.map((n) => (
                <tr key={n.id} className={cn('border-b border-slate-200 dark:border-slate-700 align-top', n.passed === false && n.failure_modes.length === 0 && 'bg-amber-50 dark:bg-amber-950/30')}>
                  <td className="px-2 py-1.5">
                    <p className="break-words">{n.note || <span className="text-slate-400">(no note)</span>}</p>
                    <p className="text-[11px] text-slate-500 truncate max-w-[30rem]">
                      {n.source} · {n.title}
                      <button onClick={() => void select(n.id)} className="ml-2 text-blue-700 dark:text-blue-300 hover:underline">open</button>
                    </p>
                  </td>
                  <td className="px-2 py-1.5">
                    {n.passed === true ? <Check size={13} className="text-emerald-600" aria-label="Acceptable" /> : n.passed === false ? <X size={13} className="text-red-600" aria-label="Not acceptable" /> : <span className="text-amber-700 dark:text-amber-300" title="No verdict yet">?</span>}
                  </td>
                  {data.modes.map((m) => {
                    const on = n.failure_modes.includes(m.mode);
                    return (
                      <td key={m.mode} className="px-2 py-1.5 text-center">
                        <input type="checkbox" checked={on} disabled={n.passed === true} aria-label={`${m.mode}: ${n.note || n.title}`}
                          title={n.passed === true ? 'Marked acceptable, so it carries no failure' : m.mode}
                          onChange={() => void run(() => api.evals.assignFailureMode({ mode: m.mode, unit_ids: [n.id], present: !on }))} />
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
            <tfoot className="sticky bottom-0 bg-slate-50 dark:bg-slate-900 font-semibold tabular-nums">
              <tr className="border-t-2 border-slate-300 dark:border-slate-600">
                <td className="px-2 py-1.5" colSpan={2}>Traces with this failure</td>
                {data.modes.map((m) => <td key={m.mode} className="px-2 py-1.5 text-center">{count(m.mode)}</td>)}
              </tr>
              <tr>
                <td className="px-2 py-1.5" colSpan={2}>Share of the {notes.length} read</td>
                {data.modes.map((m) => <td key={m.mode} className="px-2 py-1.5 text-center">{notes.length ? `${Math.round((100 * count(m.mode)) / notes.length)}%` : '–'}</td>)}
              </tr>
              <tr className="font-normal text-slate-500">
                <td className="px-2 py-1.5" colSpan={2}>Share of the {failed} not acceptable</td>
                {data.modes.map((m) => <td key={m.mode} className="px-2 py-1.5 text-center">{failed ? `${Math.round((100 * count(m.mode)) / failed)}%` : '–'}</td>)}
              </tr>
            </tfoot>
          </table>
        )}
      </div>
    </div>
  );
}
