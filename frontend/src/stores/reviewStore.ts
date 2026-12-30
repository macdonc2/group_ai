import { create } from 'zustand';
import { api } from '../lib/api';
import type { ReviewOrder, ReviewQueue, ReviewRubrics, ReviewSaveBody, ReviewShow, ReviewStep, ReviewSummary, ReviewUnit, TraceReview } from '../types';

/** Trace review: the queue of the person's own conversations, the open one, and the failure-mode counts. */
interface ReviewState {
  show: ReviewShow;
  order: ReviewOrder;
  source: string;
  mode: string; // only reviews carrying this failure mode; '' for any
  sinceDays: number; // how far back the queue reaches; older conversations ran on older code
  queue: ReviewQueue | null;
  summary: ReviewSummary | null;
  rubrics: ReviewRubrics | null; // the written rules shown beside the form; they change only with a release
  selectedId: string | null;
  detail: ReviewUnit | null;
  step: ReviewStep; // which pass of the error analysis is on screen
  roundStart: string; // 'YYYY-MM-DD': the steps only use reviews first saved from this day on; '' for all
  saving: boolean;
  error: string | null;

  load: () => Promise<void>;
  setFilter: (patch: Partial<Pick<ReviewState, 'show' | 'order' | 'source' | 'mode' | 'sinceDays'>>) => Promise<void>;
  select: (id: string | null) => Promise<void>;
  save: (body: ReviewSaveBody, thenNext: boolean) => Promise<boolean>;
  renameMode: (old: string, next: string) => Promise<void>;
  setStep: (step: ReviewStep) => void;
  setRoundStart: (day: string) => void;
  /** Save a review from a list row, without opening the conversation. */
  saveFor: (id: string, body: ReviewSaveBody) => Promise<TraceReview | null | undefined>;
}

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

const ROUND_KEY = 'evals.review.roundStart';
const isDay = (value: string) => /^\d{4}-\d{2}-\d{2}$/.test(value);

function readRoundStart(): string {
  try {
    const saved = localStorage.getItem(ROUND_KEY) ?? '';
    return isDay(saved) ? saved : '';
  } catch {
    return '';
  }
}

/** The moment a round starts, as the server wants it: midnight of that day where the reviewer is. */
export function roundStartInstant(day: string): string | undefined {
  if (!isDay(day)) return undefined;
  const [y, m, d] = day.split('-').map(Number);
  return new Date(y, m - 1, d).toISOString();
}

export const useReviewStore = create<ReviewState>()((set, get) => ({
  show: 'unreviewed',
  order: 'flagged', // what a code check flagged first, then a shuffle of the rest
  source: '',
  mode: '',
  sinceDays: 30,
  queue: null,
  summary: null,
  rubrics: null,
  selectedId: null,
  detail: null,
  step: 'read',
  roundStart: readRoundStart(),
  saving: false,
  error: null,

  load: async () => {
    const { show, order, source, mode, sinceDays } = get();
    // The form works without the rubrics, so a failure here is not shown as an error.
    if (!get().rubrics) api.evals.reviewRubrics().then((rubrics) => set({ rubrics })).catch(() => undefined);
    // Settled separately: a failed summary must not hide the queue, or the other way round.
    const [queue, summary] = await Promise.allSettled([
      api.evals.reviewQueue({ show, order, source: source || undefined, mode: mode || undefined, sinceDays }),
      api.evals.reviewSummary(),
    ]);
    const failed = [queue, summary].find((r) => r.status === 'rejected') as PromiseRejectedResult | undefined;
    set({
      ...(queue.status === 'fulfilled' ? { queue: queue.value } : {}),
      ...(summary.status === 'fulfilled' ? { summary: summary.value } : {}),
      error: failed ? message(failed.reason) : null,
    });
  },

  setFilter: async (patch) => {
    set(patch);
    await get().load();
  },

  select: async (id) => {
    set({ selectedId: id, detail: null });
    if (!id) return;
    try {
      const detail = await api.evals.reviewUnit(id);
      if (get().selectedId === id) set({ detail, error: null });
    } catch (e) {
      set({ error: message(e) });
    }
  },

  save: async (body, thenNext) => {
    const { selectedId, queue } = get();
    if (!selectedId) return false;
    set({ saving: true });
    try {
      const { review } = await api.evals.saveReview(selectedId, body);
      // The row stays where it is in the list (now marked), so "next" means the next row down
      // and the reader's place is not lost; the list is re-filtered on the next load.
      const items = (queue?.items ?? []).map((item) => (item.id === selectedId ? { ...item, review } : item));
      set({ queue: queue ? { ...queue, items } : queue, error: null });
      const detail = get().detail;
      if (detail?.id === selectedId) set({ detail: { ...detail, review } });
      api.evals.reviewSummary().then((summary) => set({ summary })).catch(() => undefined);
      if (thenNext) {
        const at = items.findIndex((item) => item.id === selectedId);
        const next = items.slice(at + 1).find((item) => !item.review) ?? null;
        await get().select(next ? next.id : null);
        if (!next) await get().load();
      }
      return true;
    } catch (e) {
      set({ error: message(e) });
      return false;
    } finally {
      set({ saving: false });
    }
  },

  setRoundStart: (day) => {
    const roundStart = isDay(day) ? day : '';
    try {
      if (roundStart) localStorage.setItem(ROUND_KEY, roundStart);
      else localStorage.removeItem(ROUND_KEY);
    } catch {
      // private browsing: the date still applies until the page is closed
    }
    set({ roundStart });
  },

  setStep: (step) => {
    set({ step, selectedId: null, detail: null });
  },

  saveFor: async (id, body) => {
    try {
      const { review } = await api.evals.saveReview(id, body);
      const queue = get().queue;
      if (queue) set({ queue: { ...queue, items: queue.items.map((item) => (item.id === id ? { ...item, review } : item)) }, error: null });
      api.evals.reviewSummary().then((summary) => set({ summary })).catch(() => undefined);
      return review;
    } catch (e) {
      set({ error: message(e) });
      return undefined;
    }
  },

  renameMode: async (old, next) => {
    try {
      await api.evals.renameFailureMode(old, next);
      if (get().mode === old) set({ mode: '' });
      await get().load();
      const { selectedId } = get();
      if (selectedId) await get().select(selectedId);
    } catch (e) {
      set({ error: message(e) });
    }
  },
}));
