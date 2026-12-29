import { useEffect, useRef, useState } from 'react';
import { cn } from '../../lib/utils';
import type { NewsStory } from '../../types/news';
import { useApiImage } from '../recipes/images';
import { TOPICS } from './topics';

/** The story's picture from our own API, asked for when it is about to be seen: the server copies
    each one from its site the first time. Until then, and when there is none, the topic's icon. */
export function StoryPicture({ story, className }: { story: NewsStory; className?: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);
  const address = useApiImage(near && story.has_image ? `/news/${story.id}/image` : null);
  const { icon: Icon, text, tint } = TOPICS[story.topic];

  useEffect(() => {
    if (near || !box.current) return;
    const watcher = new IntersectionObserver((seen) => {
      if (seen.some((entry) => entry.isIntersecting)) setNear(true);
    }, { rootMargin: '400px' });
    watcher.observe(box.current);
    return () => watcher.disconnect();
  }, [near]);

  return (
    <div ref={box} className={cn('relative grid place-items-center overflow-hidden rounded-lg', tint, className)}>
      <Icon className={cn('w-1/4 h-1/4 opacity-60', text)} aria-hidden="true" />
      {address && <img src={address} alt="" className="absolute inset-0 w-full h-full object-cover bg-white" />}
    </div>
  );
}
