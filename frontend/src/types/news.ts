export type NewsTopic = 'science' | 'technology' | 'ai' | 'good_news' | 'funny' | 'houston';
export type NewsMark = 'saved' | 'hidden';

export interface NewsStory {
  id: string;
  title: string;
  summary: string;
  url: string;
  source_id: string;
  source: string;
  topic: NewsTopic;
  published_at: string;
  has_image: boolean;
}

export interface NewsPage {
  stories: NewsStory[];
  /** Newer stories are being collected or checked; ask again in a few seconds. */
  refreshing: boolean;
  /** Stories held back because no model has labelled them yet, whatever their topic. */
  unchecked: number;
  /** Why they are held back, when it will not sort itself out in a moment. */
  check_problem: string | null;
}

export interface NewsSource {
  id: string;
  name: string;
  topic: NewsTopic;
  homepage: string;
  /** null: never read yet. */
  checked_at: string | null;
  ok: boolean | null;
  /** Why the last visit failed. */
  note: string | null;
}
