import { create } from 'zustand';
import { api } from '../lib/api';
import { errorText } from './recipeStore';
import type { NewsMark, NewsPage, NewsSource, NewsStory, NewsTopic } from '../types/news';

const PAGE = 50;
const MOST = 200; // the largest page the server gives
const ASK_AGAIN_MS = 3000;
const ASK_AT_MOST = 100;
const MISSES = 3; // unanswered questions in a row before the person is told

interface NewsState {
  topic: NewsTopic | null;
  stories: NewsStory[];
  saved: NewsStory[];
  sources: NewsSource[];
  status: Omit<NewsPage, 'stories'> | null;
  /** Stories that arrived while the person was reading. They are shown when asked for, so the page does not jump. */
  arrived: number;
  loading: boolean;
  loadingMore: boolean;
  hasMore: boolean;
  error: string | null;
  undo: { text: string; run: () => void; hid?: NewsStory[] } | null;

  open: () => Promise<void>;
  leave: () => void;
  setTopic: (topic: NewsTopic | null) => void;
  reload: () => Promise<void>;
  loadMore: () => Promise<void>;
  setSaved: (story: NewsStory, saved: boolean) => void;
  hide: (story: NewsStory) => void;
  dismiss: () => void;
}

let ticket = 0; // an answer to an older question is dropped
let timer: ReturnType<typeof setTimeout> | undefined;
let marking: Promise<void> = Promise.resolve(); // one change at a time, so an undo cannot overtake what it undoes
const hidden = new Set<string>(); // so that a page asked for before the hiding does not bring the story back

export const useNewsStore = create<NewsState>((set, get) => {
  const visible = (page: NewsPage) => page.stories.filter((story) => !hidden.has(story.id));

  const take = (page: NewsPage, limit: number) => {
    const { stories, ...status } = page;
    set({ stories: visible(page), status, hasMore: stories.length === limit, arrived: 0, loading: false });
  };

  const loadSources = async () => {
    try {
      set({ sources: await api.newsSources() });
    } catch (error) {
      set({ error: errorText(error, 'Could not load the list of sources.') });
    }
  };

  /** While the server is still collecting or checking, ask again until it is done. */
  const askAgain = (mine: number, attempt = 1, missed = 0) => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const limit = Math.min(MOST, Math.max(PAGE, get().stories.length));
      try {
        const page = await api.news(get().topic, limit);
        if (mine !== ticket) return;
        const shown = new Set(get().stories.map((story) => story.id));
        if (shown.size === 0) {
          take(page, limit);
        } else {
          const { stories, ...status } = page;
          const last = get().stories[get().stories.length - 1].published_at;
          // An unseen story below the last one shown is not new, it is what "Load more" is for.
          const fresh = stories.filter((story) => !shown.has(story.id) && !hidden.has(story.id)
            && (!get().hasMore || story.published_at > last));
          set({ status, arrived: fresh.length });
        }
        if (page.refreshing && attempt < ASK_AT_MOST) {
          askAgain(mine, attempt + 1);
        } else {
          set((s) => ({ status: s.status && { ...s.status, refreshing: false } }));
          void loadSources();
        }
      } catch (error) {
        if (mine !== ticket) return;
        if (missed + 1 < MISSES) askAgain(mine, attempt + 1, missed + 1);
        else set({ status: null, error: errorText(error, 'Could not check for new stories.') });
      }
    }, ASK_AGAIN_MS);
  };

  const mark = (story: NewsStory, kind: NewsMark, on: boolean, failure: string) => {
    marking = marking.then(async () => {
      try {
        await api.markNews(story.id, kind, on);
      } catch (error) {
        if (kind === 'hidden') hidden.delete(story.id);
        set({ error: errorText(error, failure), undo: null });
        await Promise.all([get().reload(), loadSaved()]); // show what the server has
      }
    });
    return marking;
  };

  const loadSaved = async () => {
    try {
      set({ saved: await api.savedNews() });
    } catch (error) {
      set({ error: errorText(error, 'Could not load your saved stories.') });
    }
  };

  return {
    topic: null,
    stories: [],
    saved: [],
    sources: [],
    status: null,
    arrived: 0,
    loading: true,
    loadingMore: false,
    hasMore: false,
    error: null,
    undo: null,

    open: async () => {
      set({ error: null, undo: null });
      await Promise.all([get().reload(), loadSaved(), loadSources()]);
    },

    leave: () => {
      ticket += 1;
      clearTimeout(timer);
    },

    setTopic: (topic) => {
      set({ topic, stories: [], arrived: 0, hasMore: false });
      void get().reload();
    },

    reload: async () => {
      const mine = ++ticket;
      clearTimeout(timer);
      const limit = Math.min(MOST, Math.max(PAGE, get().stories.length));
      set({ loading: true, loadingMore: false });
      try {
        const page = await api.news(get().topic, limit);
        if (mine !== ticket) return;
        take(page, limit);
        if (page.refreshing) askAgain(mine);
        else void loadSources();
      } catch (error) {
        if (mine === ticket) set({ loading: false, error: errorText(error, 'Could not load the news.') });
      }
    },

    loadMore: async () => {
      if (get().loadingMore) return;
      const mine = ticket;
      set({ loadingMore: true });
      try {
        const page = await api.news(get().topic, PAGE, get().stories.length);
        if (mine !== ticket) return;
        const shown = new Set(get().stories.map((story) => story.id));
        set((s) => ({
          stories: [...s.stories, ...visible(page).filter((story) => !shown.has(story.id))],
          hasMore: page.stories.length === PAGE,
          loadingMore: false,
        }));
      } catch (error) {
        if (mine === ticket) set({ loadingMore: false, error: errorText(error, 'Could not load more stories.') });
      }
    },

    setSaved: (story, saved) => {
      set((s) => ({
        saved: saved ? [story, ...s.saved.filter((other) => other.id !== story.id)] : s.saved.filter((other) => other.id !== story.id),
        error: null,
        undo: saved ? null : { text: `Removed “${story.title}” from your saved stories.`, run: () => get().setSaved(story, true) },
      }));
      void mark(story, 'saved', saved, 'Could not change your saved stories.');
    },

    hide: (story) => {
      hidden.add(story.id);
      // One undo brings back everything hidden since the notice appeared: there is no other way back.
      const hid = [...(get().undo?.hid ?? []), story];
      set((s) => ({
        stories: s.stories.filter((other) => other.id !== story.id),
        error: null,
        undo: {
          hid,
          text: hid.length === 1 ? `Hid “${story.title}”.` : `Hid ${hid.length} stories.`,
          run: () => {
            set({ undo: null });
            hid.forEach((each) => {
              hidden.delete(each.id);
              void mark(each, 'hidden', false, 'Could not bring that story back.');
            });
            void marking.then(() => get().reload());
          },
        },
      }));
      const marked = mark(story, 'hidden', true, 'Could not hide that story.');
      if (get().stories.length === 0 && get().hasMore) void marked.then(() => get().reload());
    },

    dismiss: () => set({ error: null, undo: null }),
  };
});
