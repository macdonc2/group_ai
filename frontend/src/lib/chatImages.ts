// Images the backend places in a chat reply (src/agent_system/adapters/outbound/llm/images.py).
// Only this exact shape is drawn: a path on this app that ends in an id the backend made.
// The caption and the source are fetched from the saved record by that id, so nothing in the
// reply text can choose what is loaded or what the caption says. Any other image in a reply
// is not drawn at all.

const IMAGE_PATH_PREFIX = '/api/v1/chat-images/';
const MAX_IMAGES = 3; // same as MAX_IMAGES_PER_REPLY in the backend's images.py
const IMAGE_ID = /^[0-9a-f]{32}$/;
const PLACED = /!\[[^\]\n]*\]\(\/api\/v1\/chat-images\/([0-9a-f]{32})\)/g;
// While a reply is still streaming it shows the model's tags ("[[image:img2]]"); the finished
// reply has them replaced or removed by the backend. Hide them, and a tag cut off mid-stream.
const TAG = /\[\[\s*image:[^\]\n]{0,60}\]\]/gi;
const CUT_OFF_TAG = /\[\[?[^\]\n]{0,60}$/;

/** The image id in an <img> address of our shape, or null for any other address. */
export function chatImageId(src: string | undefined): string | null {
  if (!src || !src.startsWith(IMAGE_PATH_PREFIX)) return null;
  const id = src.slice(IMAGE_PATH_PREFIX.length);
  return IMAGE_ID.test(id) ? id : null;
}

/** The ids a message may draw: the first few of our shape, without repeats. */
export function drawableImageIds(text: string): Set<string> {
  const ids = new Set<string>();
  for (const match of text.matchAll(PLACED)) {
    ids.add(match[1]);
    if (ids.size === MAX_IMAGES) break;
  }
  return ids;
}

export function hideImageTags(text: string, streaming: boolean): string {
  const cleaned = text.replace(TAG, '');
  return streaming ? cleaned.replace(CUT_OFF_TAG, '') : cleaned;
}
