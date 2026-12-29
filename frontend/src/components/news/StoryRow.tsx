import { Bookmark, BookmarkCheck, EyeOff } from 'lucide-react';
import { cn, formatTimestamp } from '../../lib/utils';
import { useNewsStore } from '../../stores/newsStore';
import type { NewsStory } from '../../types/news';
import { StoryPicture } from './StoryPicture';
import { TOPICS } from './topics';

const ACTION = 'inline-flex items-center gap-1.5 px-2 py-1 -ml-2 mr-3 rounded text-xs font-medium transition-colors text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 hover:text-slate-800 dark:hover:text-slate-100';

/** Hiding removes the focused button, so keyboard focus moves to the next story's (or the one before). */
function focusNeighbour(button: HTMLElement) {
  const all = [...document.querySelectorAll<HTMLElement>('[data-hide-story]')];
  const at = all.indexOf(button);
  (all[at + 1] ?? all[at - 1])?.focus({ preventScroll: true });
}

export function StoryRow({ story }: { story: NewsStory }) {
  const saved = useNewsStore((s) => s.saved.some((other) => other.id === story.id));
  const setSaved = useNewsStore((s) => s.setSaved);
  const hide = useNewsStore((s) => s.hide);
  const topic = TOPICS[story.topic];

  return (
    <article className="py-4 flex gap-4 sm:gap-6">
      <div className="flex-1 min-w-0">
        <p className="text-xs text-slate-500 dark:text-slate-400">
          <span className={cn('font-semibold', topic.text)}>{topic.label}</span>
          {' · '}{story.source}{' · '}
          <time dateTime={story.published_at}>{formatTimestamp(new Date(story.published_at))}</time>
        </p>
        <h3 className="mt-1 text-base sm:text-lg font-semibold leading-snug break-words">
          <a href={story.url} target="_blank" rel="noopener noreferrer" className="hover:underline underline-offset-2">
            {story.title}
          </a>
        </h3>
        {story.summary && (
          <p className="mt-1 text-sm leading-relaxed text-slate-600 dark:text-slate-300 line-clamp-2 break-words">{story.summary}</p>
        )}
        <div className="mt-1.5">
          <button
            type="button"
            aria-pressed={saved}
            aria-label={`Save ${story.title}`}
            onClick={() => setSaved(story, !saved)}
            className={cn(ACTION, saved && 'text-blue-600 dark:text-blue-400')}
          >
            {saved ? <BookmarkCheck size={15} /> : <Bookmark size={15} />}
            {saved ? 'Saved' : 'Save'}
          </button>
          <button
            type="button"
            data-hide-story
            aria-label={`Hide ${story.title}`}
            onClick={(e) => { focusNeighbour(e.currentTarget); hide(story); }}
            className={ACTION}
          >
            <EyeOff size={15} />
            Hide
          </button>
        </div>
      </div>
      {story.has_image && (
        <a href={story.url} target="_blank" rel="noopener noreferrer" tabIndex={-1} aria-hidden="true" className="shrink-0">
          <StoryPicture story={story} className="w-24 h-24 sm:w-44 sm:h-28" />
        </a>
      )}
    </article>
  );
}
