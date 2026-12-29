import { AlertTriangle, ChevronDown } from 'lucide-react';
import { cn, formatTimestamp } from '../../lib/utils';
import type { NewsSource } from '../../types/news';

const ago = (when: string | null) => (when ? formatTimestamp(new Date(when)).replace('Just now', 'just now') : '');

/** One line on how reading the sources went, which opens into the list. Failing ones come first. */
export function SourceStatus({ sources }: { sources: NewsSource[] }) {
  if (sources.length === 0) return null;
  const failing = sources.filter((source) => source.ok === false);
  const ordered = [...failing, ...sources.filter((source) => source.ok !== false)];

  return (
    <details className="group text-xs">
      <summary className={cn(
        'inline-flex items-center gap-1.5 py-1 cursor-pointer list-none [&::-webkit-details-marker]:hidden',
        failing.length ? 'font-medium text-amber-700 dark:text-amber-300' : 'text-slate-500 dark:text-slate-400',
      )}>
        {failing.length > 0 && <AlertTriangle size={14} aria-hidden="true" />}
        {failing.length > 0
          ? `${failing.length} of ${sources.length} sources could not be read`
          : `${sources.length} sources`}
        <ChevronDown size={14} className="transition-transform group-open:rotate-180" aria-hidden="true" />
      </summary>
      <ul className="mt-1 rounded-lg border border-slate-200 dark:border-slate-700 divide-y divide-slate-200 dark:divide-slate-700">
        {ordered.map((source) => (
          <li key={source.id} className="px-3 py-1 md:py-2 flex items-center gap-x-3">
            <a href={source.homepage} target="_blank" rel="noopener noreferrer" className="shrink-0 max-w-1/2 inline-flex items-center font-medium hover:underline">{source.name}</a>
            <span className={source.ok === false ? 'text-amber-700 dark:text-amber-300' : 'text-slate-500 dark:text-slate-400'}>
              {source.ok === false && `${source.note ?? 'It could not be read.'} Tried ${ago(source.checked_at)}.`}
              {source.ok === true && `Read ${ago(source.checked_at)}`}
              {source.ok === null && 'Not read yet'}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}
