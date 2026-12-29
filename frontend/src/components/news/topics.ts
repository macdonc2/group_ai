import { Bot, Cpu, FlaskConical, Laugh, MapPin, Sun, type LucideIcon } from 'lucide-react';
import type { NewsTopic } from '../../types/news';

interface TopicLook {
  label: string;
  icon: LucideIcon;
  text: string;
  tint: string;
}

export const TOPICS: Record<NewsTopic, TopicLook> = {
  science: { label: 'Science', icon: FlaskConical, text: 'text-emerald-700 dark:text-emerald-300', tint: 'bg-emerald-100 dark:bg-emerald-950' },
  technology: { label: 'Technology', icon: Cpu, text: 'text-sky-700 dark:text-sky-300', tint: 'bg-sky-100 dark:bg-sky-950' },
  ai: { label: 'AI & ML', icon: Bot, text: 'text-violet-700 dark:text-violet-300', tint: 'bg-violet-100 dark:bg-violet-950' },
  good_news: { label: 'Good news', icon: Sun, text: 'text-amber-700 dark:text-amber-300', tint: 'bg-amber-100 dark:bg-amber-950' },
  funny: { label: 'Funny', icon: Laugh, text: 'text-pink-700 dark:text-pink-300', tint: 'bg-pink-100 dark:bg-pink-950' },
  houston: { label: 'Houston', icon: MapPin, text: 'text-orange-700 dark:text-orange-300', tint: 'bg-orange-100 dark:bg-orange-950' },
};

export const TOPIC_ORDER = Object.keys(TOPICS) as NewsTopic[];
