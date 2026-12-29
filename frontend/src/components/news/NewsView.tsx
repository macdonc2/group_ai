import { useEffect, useRef } from 'react';
import { AlertCircle, Loader2, Newspaper, X } from 'lucide-react';
import { cn } from '../../lib/utils';
import { useNewsStore } from '../../stores/newsStore';
import { byDay } from './days';
import { SourceStatus } from './SourceStatus';
import { StoryRow } from './StoryRow';
import { TOPIC_ORDER, TOPICS } from './topics';

const AMBER = 'text-amber-900 dark:text-amber-200 bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800';
const stories = (count: number) => `${count} ${count === 1 ? 'story' : 'stories'}`;

/** The News tab: the collected stories by day, one topic or all of them. */
export function NewsView() {
  const { topic, stories: shown, sources, status, arrived, loading, loadingMore, hasMore, error, undo } = useNewsStore();
  const { open, leave, setTopic, reload, loadMore, dismiss } = useNewsStore();
  const scroller = useRef<HTMLDivElement>(null);

  useEffect(() => {
    void open();
    return leave;
  }, [open, leave]);

  const toTop = () => scroller.current?.scrollTo({ top: 0 });

  return (
    <div className="flex-1 min-h-0 flex flex-col relative">
      <div className="shrink-0 border-b border-slate-200 dark:border-slate-700">
        <div className="max-w-3xl mx-auto px-4 py-2 flex gap-1.5 overflow-x-auto" role="group" aria-label="Topic">
          {[null, ...TOPIC_ORDER].map((value) => (
            <button
              key={value ?? 'all'}
              type="button"
              aria-pressed={topic === value}
              onClick={() => { setTopic(value); toTop(); }}
              className={cn(
                'shrink-0 px-3 py-1.5 rounded-full text-sm font-medium transition-colors',
                topic === value
                  ? 'bg-blue-600 text-white'
                  : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800',
              )}
            >
              {value ? TOPICS[value].label : 'All'}
            </button>
          ))}
        </div>
      </div>

      <div ref={scroller} className="flex-1 min-h-0 overflow-y-auto">
        <div className="max-w-3xl mx-auto px-4 pt-2 pb-24">
          <SourceStatus sources={sources} />

          {error && (
            <div role="alert" className={cn('mt-2 flex items-start gap-2 text-sm rounded-lg px-3 py-2', AMBER)}>
              <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
              <span className="flex-1">{error}</span>
              <button type="button" onClick={dismiss} aria-label="Dismiss"><X className="w-4 h-4" /></button>
            </div>
          )}

          {shown.length > 0 && status && status.unchecked > 0 && (
            <p role="status" className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {status.check_problem
                ? `${stories(status.unchecked)} held back until checked. ${status.check_problem}`
                : `Checking ${stories(status.unchecked)}…`}
            </p>
          )}

          {arrived > 0 && (
            <div className="sticky top-2 z-10 flex justify-center">
              <button
                type="button"
                onClick={() => { void reload(); toTop(); }}
                className="px-4 py-1.5 rounded-full text-sm font-medium bg-blue-600 text-white shadow-lg hover:bg-blue-700"
              >
                Show {arrived} new {arrived === 1 ? 'story' : 'stories'}
              </button>
            </div>
          )}

          {shown.length > 0 ? (
            byDay(shown).map((group) => (
              <section key={group.day} className="mt-5">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">{group.day}</h2>
                <div className="divide-y divide-slate-200 dark:divide-slate-700">
                  {group.stories.map((story) => <StoryRow key={story.id} story={story} />)}
                </div>
              </section>
            ))
          ) : (
            <NothingShown />
          )}

          {hasMore && shown.length > 0 && (
            <div className="mt-4 text-center">
              <button
                type="button"
                onClick={() => void loadMore()}
                disabled={loadingMore || loading}
                className="px-4 py-2 rounded-lg border border-slate-300 dark:border-slate-600 text-sm font-medium hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-60"
              >
                {loadingMore ? 'Loading…' : 'Load more'}
              </button>
            </div>
          )}
        </div>
      </div>

      {undo && (
        <div className="absolute inset-x-0 bottom-4 px-4 z-20 flex justify-center pointer-events-none">
          <div role="status" className="pointer-events-auto max-w-lg min-w-0 flex items-center gap-3 rounded-lg px-4 py-2 text-sm shadow-lg bg-slate-800 text-white dark:bg-slate-100 dark:text-slate-900">
            <span className="min-w-0 truncate">{undo.text}</span>
            <button type="button" onClick={undo.run} className="font-semibold underline underline-offset-2">Undo</button>
            <button type="button" onClick={dismiss} aria-label="Dismiss"><X size={15} /></button>
          </div>
        </div>
      )}
    </div>
  );
}

/** An empty feed always says which kind of empty it is. */
function NothingShown() {
  const { topic, sources, status, loading, open } = useNewsStore();
  const read = sources.filter((source) => source.ok !== null);
  const waiting = status?.unchecked ?? 0;

  let title = topic ? `No ${TOPICS[topic].label} stories right now` : 'No stories right now';
  let detail = 'Nothing from the last 30 days is left to show.';
  let warn = false;
  if (waiting > 0 && status?.check_problem) {
    title = `${stories(waiting)} waiting to be checked`;
    detail = status.check_problem;
    warn = true;
  } else if (loading || status?.refreshing) {
    title = waiting > 0 ? `Checking ${stories(waiting)}…` : 'Collecting stories…';
    detail = 'The first visit can take a minute.';
  } else if (!status) {
    title = 'The news could not be loaded';
    detail = 'The message above says why.';
    warn = true;
  } else if (waiting > 0) {
    title = `${stories(waiting)} not checked yet`;
    detail = 'They are checked the next time you open the news.';
  } else if (read.length > 0 && read.every((source) => source.ok === false)) {
    title = 'None of the sources could be read';
    detail = 'The list above says why. They are tried again after half an hour.';
    warn = true;
  } else if (sources.length > 0 && read.length === 0) {
    title = 'No source has been read yet';
    detail = 'Reading the sources may be turned off on the server.';
  }
  const Icon = warn ? AlertCircle : loading || status?.refreshing ? Loader2 : Newspaper;

  return (
    <div role="status" className={cn('mt-10 mx-auto max-w-md text-center rounded-xl px-6 py-8', warn && AMBER)}>
      <Icon className={cn('w-9 h-9 mx-auto mb-3 opacity-60', Icon === Loader2 && 'animate-spin')} aria-hidden="true" />
      <p className="font-medium">{title}</p>
      <p className="text-sm mt-1 opacity-80">{detail}</p>
      {!status && !loading && (
        <button type="button" onClick={() => void open()} className="mt-3 px-3 py-1.5 rounded-lg text-sm font-medium bg-blue-600 text-white hover:bg-blue-700">
          Try again
        </button>
      )}
    </div>
  );
}
