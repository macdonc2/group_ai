import { X } from 'lucide-react';
import { useNewsStore } from '../../stores/newsStore';
import { StoryPicture } from './StoryPicture';

/** Sidebar: the stories the person saved. Each opens on its own site. */
export function SavedStories() {
  const saved = useNewsStore((s) => s.saved);
  const setSaved = useNewsStore((s) => s.setSaved);

  return (
    <div className="flex flex-col h-full">
      <div className="p-4 border-b border-slate-200 dark:border-slate-700">
        <h2 className="font-semibold text-sm">Saved stories</h2>
        <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
          {saved.length === 0 ? 'Stories you save show up here and stay.' : `${saved.length} saved`}
        </p>
      </div>
      <ul className="flex-1 overflow-y-auto p-2 space-y-0.5">
        {saved.map((story) => (
          <li key={story.id} className="flex items-center rounded-lg hover:bg-slate-200/60 dark:hover:bg-slate-700/60">
            <a href={story.url} target="_blank" rel="noopener noreferrer" className="flex-1 min-w-0 flex items-center gap-2.5 p-2">
              <StoryPicture story={story} className="w-11 h-11 shrink-0" />
              <span className="min-w-0">
                <span className="text-sm font-medium leading-snug line-clamp-2">{story.title}</span>
                <span className="block text-xs text-slate-500 dark:text-slate-400 truncate">{story.source}</span>
              </span>
            </a>
            <button
              type="button"
              aria-label={`Remove ${story.title} from saved stories`}
              onClick={() => setSaved(story, false)}
              className="p-2 shrink-0 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
            >
              <X size={15} />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
