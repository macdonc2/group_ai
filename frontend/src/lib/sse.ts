import type { StreamEvent } from '../types';
import { useAuthStore } from '../stores/authStore';

export interface SSEOptions {
  onEvent: (event: StreamEvent) => void;
  onError?: (error: Error) => void;
  onComplete?: () => void;
}

/** Why a chat stream failed, in words a person can act on. */
export function streamFailureMessage(status: number): string {
  if (status === 401) return 'Your sign-in has expired. Please sign in again.';
  if (status === 413 || status === 414 || status === 431) {
    return 'That message is too long to send. Try sending it in smaller parts.';
  }
  if (status === 422) return 'That message could not be sent. It may be empty.';
  if (status === 429) return 'Too many messages at once. Wait a moment and try again.';
  if (status >= 500) return `The server had a problem (${status}). Please try again.`;
  return `The message could not be sent (${status}).`;
}

/** Complete `data:` events in `buffer`, and what is left over until more text arrives. */
export function takeEvents(buffer: string): { events: string[]; rest: string } {
  const events: string[] = [];
  let rest = buffer.replace(/\r\n/g, '\n');
  let cut = rest.indexOf('\n\n');
  while (cut !== -1) {
    const data = rest
      .slice(0, cut)
      .split('\n')
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart())
      .join('\n');
    if (data) events.push(data);
    rest = rest.slice(cut + 2);
    cut = rest.indexOf('\n\n');
  }
  return { events, rest };
}

// Streams one chat turn. A POST read with fetch (not EventSource): the message travels in the
// request body and the token in a header, so a long message is not limited by the length of a
// URL, and neither ends up in an address or an access log.
export function createSSEConnection(
  message: string,
  conversationId: string | null,
  options: SSEOptions,
  persona?: string | null,
  engine?: 'fsm' | 'loop' | null
): { abort: () => void } {
  const controller = new AbortController();
  let finished = false;
  const complete = () => {
    if (finished) return;
    finished = true;
    options.onComplete?.();
  };
  const fail = (text: string) => {
    if (finished) return;
    options.onError?.(new Error(text));
    complete();
  };

  const token = useAuthStore.getState().token;
  const body = {
    message,
    conversation_id: conversationId || undefined,
    persona: persona && persona !== 'none' ? persona : undefined,
    // Superusers can pick the chat engine per message; the server ignores it for everyone else
    engine: engine || undefined,
  };

  void (async () => {
    let response: Response;
    try {
      response = await fetch('/api/v1/agent/chat/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(body),
        signal: controller.signal,
      });
    } catch {
      if (!controller.signal.aborted) fail('Could not reach the server. Check your connection and try again.');
      return;
    }
    if (!response.ok || !response.body) {
      if (response.status === 401) useAuthStore.getState().logout();
      fail(streamFailureMessage(response.status));
      return;
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let ended = false; // a "response" or "error" event arrived: the turn is over
    try {
      while (!ended) {
        const { done, value } = await reader.read();
        if (done) break;
        const taken = takeEvents(buffer + decoder.decode(value, { stream: true }));
        buffer = taken.rest;
        for (const raw of taken.events) {
          let event: StreamEvent;
          try {
            event = JSON.parse(raw) as StreamEvent;
          } catch (error) {
            console.error('Failed to parse SSE event:', error);
            continue;
          }
          options.onEvent(event);
          if (event.event_type === 'response' || event.event_type === 'error') ended = true;
        }
      }
    } catch {
      if (controller.signal.aborted) return;
    }
    if (ended) {
      complete();
      void reader.cancel().catch(() => undefined);
    } else fail('The connection dropped before the reply finished. Reload to see whether it was saved.');
  })();

  return {
    abort: () => {
      controller.abort();
      complete();
    },
  };
}


// ---------------------------------------------------------------------------
// Generic SSE over EventSource (used by Deep Research, whose requests carry no long text).
// ---------------------------------------------------------------------------

export interface GenericSSEOptions<E> {
  onEvent: (event: E) => void;
  onError?: (error: Error) => void;
  onComplete?: () => void;
  /** event_type values that end the stream. */
  terminalEvents: string[];
}

export function createGenericSSE<E extends { event_type: string }>(
  path: string,
  params: Record<string, string>,
  options: GenericSSEOptions<E>
): { abort: () => void } {
  const search = new URLSearchParams(params);
  const token = useAuthStore.getState().token;
  if (token) search.append('token', token);

  const eventSource = new EventSource(`${path}?${search.toString()}`);
  let closed = false;
  const finish = () => {
    if (closed) return;
    closed = true;
    eventSource.close();
    options.onComplete?.();
  };

  eventSource.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data) as E;
      options.onEvent(data);
      if (options.terminalEvents.includes(data.event_type)) finish();
    } catch (error) {
      console.error('Failed to parse SSE event:', error);
    }
  };

  eventSource.onerror = () => {
    if (closed) return;
    closed = true;
    eventSource.close();
    options.onError?.(new Error('Connection lost'));
    options.onComplete?.();
  };

  return { abort: finish };
}
