import type { NewsStory } from '../../types/news';

const sameDay = (a: Date, b: Date) => a.toDateString() === b.toDateString();

function dayName(when: Date): string {
  const now = new Date();
  if (when > now || sameDay(when, now)) return 'Today';
  if (sameDay(when, new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1))) return 'Yesterday';
  return when.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' });
}

/** Stories, already newest first, under the day they came out where the reader is. */
export function byDay(stories: NewsStory[]): { day: string; stories: NewsStory[] }[] {
  const groups: { day: string; stories: NewsStory[] }[] = [];
  for (const story of stories) {
    const day = dayName(new Date(story.published_at));
    const last = groups[groups.length - 1];
    if (last?.day === day) last.stories.push(story);
    else groups.push({ day, stories: [story] });
  }
  return groups;
}
