import { useEffect, useState } from 'react';
import { ImageOff } from 'lucide-react';
import { api } from '../../lib/api';
import type { ChatImageDetails } from '../../types';

type Loaded = { details: ChatImageDetails; url: string | null };

// One fetch per image for the life of the page: a message list re-renders on every streamed
// chunk, and the picture must not flicker or be fetched again each time.
const cache = new Map<string, Promise<Loaded | null>>();

function load(id: string): Promise<Loaded | null> {
  let pending = cache.get(id);
  if (!pending) {
    pending = Promise.all([api.chatImageDetails(id), api.fetchImage(`/chat-images/${id}/file`)])
      .then(([details, blob]) => ({ details, url: blob ? URL.createObjectURL(blob) : null }))
      .catch(() => {
        cache.delete(id); // a failed load may be tried again on the next visit
        return null;
      });
    cache.set(id, pending);
  }
  return pending;
}

function sourceLink(details: ChatImageDetails) {
  let host = '';
  try {
    const parsed = new URL(details.page_url);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') host = parsed.hostname.replace(/^www\./, '');
  } catch {
    host = '';
  }
  if (!host) return null;
  return (
    <a href={details.page_url} target="_blank" rel="noopener noreferrer nofollow" className="underline underline-offset-2">
      {details.page_title ? `${details.page_title} (${host})` : host}
    </a>
  );
}

/** An image the backend placed in a reply, with the source's own caption and a link to the page. */
export function ChatImage({ id, alt }: { id: string; alt: string }) {
  const [loaded, setLoaded] = useState<Loaded | null | undefined>(undefined);
  const [broken, setBroken] = useState(false);

  useEffect(() => {
    let current = true;
    load(id).then((result) => {
      if (current) setLoaded(result);
    });
    return () => {
      current = false;
    };
  }, [id]);

  const frame =
    'not-prose my-3 overflow-hidden rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900';

  if (loaded === undefined) {
    return <div className={`${frame} h-40 animate-pulse`} role="img" aria-label={`Loading image: ${alt}`} />;
  }

  const details = loaded?.details;
  const source = details ? sourceLink(details) : null;
  const caption = (
    <figcaption className="px-3 py-2 text-xs leading-snug text-slate-600 dark:text-slate-300 break-words">
      {details?.caption && <span className="block text-slate-800 dark:text-slate-100">{details.caption}</span>}
      {source && <span className="block">Source: {source}</span>}
    </figcaption>
  );

  if (!loaded || !loaded.url || broken) {
    // Never a broken-image icon: say so in words and keep the source, which is still worth having.
    return (
      <figure className={frame}>
        <div className="flex items-center gap-2 px-3 py-3 text-xs text-slate-500 dark:text-slate-400">
          <ImageOff className="w-4 h-4 shrink-0" />
          <span>Image unavailable{alt ? `: ${alt}` : ''}</span>
        </div>
        {details && caption}
      </figure>
    );
  }

  return (
    <figure className={frame}>
      <img
        src={loaded.url}
        alt={details?.alt || alt}
        width={details?.width}
        height={details?.height}
        onError={() => setBroken(true)}
        className="block w-full h-auto max-h-[28rem] object-contain bg-white"
      />
      {caption}
    </figure>
  );
}
