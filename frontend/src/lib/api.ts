import type { GraphData } from '../components/knowledge/graphModel';
import type { GraphAskResponse } from '../components/knowledge/GraphAskPanel';
import type { 
  ChatImageDetails,
  AgentResponse, 
  ConversationListItem, 
  ConversationDetail,
  LatestTurnTrace,
  Group,
  GroupDetail,
  GroupConversation,
  GroupConversationDetail,
  ExtractedEvent,
  SocialSuggestion,
  GroupSummary,
  ResearchListItem,
  ResearchDetail,
  EvalSuite,
  EvalRunItem,
  EvalRunDetail,
  EvalCaseRow,
  EvalCaseDetail,
  ReviewOrder,
  ReviewQueue,
  ReviewShow,
  ReviewSummary,
  CheckAgreement,
  DraftCase,
  ReviewUnit,
  TraceReview,
  FsmTopology,
  TracedConversation,
  ConversationTrace,
  RunComparison,
  CalibrationReport,
  HumanLabels,
} from '../types';
import type { JournalDays, JournalEntry, JournalMessage, JournalStreamEvent } from '../types/journal';
import type {
  ImportResult,
  IngredientGroup,
  PhotoCredit,
  PitchRequest,
  RecipeCard,
  RecipeDetail,
  RecipesStatus,
  RecipeStreamEvent,
  RecipeUnit,
  UnitSystem,
} from '../types/recipes';
import type {
  ItemKind,
  ItemRole,
  NewScamCall,
  ScamCallDetail,
  ScamCallPatch,
  ScamCallSummary,
  ScamStatus,
  SharedEntry,
  SharedStatus,
} from '../types/scamcalls';
import { useAuthStore } from '../stores/authStore';

const API_BASE = '/api/v1';

class ApiError extends Error {
  status: number;
  
  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

function getAuthHeaders(): Record<string, string> {
  const token = useAuthStore.getState().token;
  if (token) {
    return { 'Authorization': `Bearer ${token}` };
  }
  return {};
}

async function fetchApi<T>(
  endpoint: string,
  options?: RequestInit
): Promise<T> {
  const response = await fetch(`${API_BASE}${endpoint}`, {
    headers: {
      'Content-Type': 'application/json',
      ...getAuthHeaders(),
      ...options?.headers,
    },
    ...options,
  });

  if (!response.ok) {
    // Handle 401 by clearing auth state
    if (response.status === 401) {
      useAuthStore.getState().logout();
    }
    
    const error = await response.text();
    throw new ApiError(response.status, error);
  }

  // Handle 204 No Content (e.g., DELETE responses)
  if (response.status === 204) {
    return undefined as T;
  }

  return response.json();
}

export const api = {
  // Agent
  chat: async (message: string, conversationId?: string, persona?: string | null): Promise<AgentResponse> => {
    return fetchApi<AgentResponse>('/agent/chat', {
      method: 'POST',
      body: JSON.stringify({
        message,
        conversation_id: conversationId,
        persona: persona && persona !== 'none' ? persona : undefined,
      }),
    });
  },

  // Conversations
  listConversations: async (): Promise<ConversationListItem[]> => {
    return fetchApi<ConversationListItem[]>('/conversations');
  },

  getConversation: async (id: string): Promise<ConversationDetail> => {
    return fetchApi<ConversationDetail>(`/conversations/${id}`);
  },

  /** Steps of the conversation's newest turn; rejects (404) when there is none of the caller's. */
  getConversationTrace: async (id: string): Promise<LatestTurnTrace> => {
    return fetchApi<LatestTurnTrace>(`/conversations/${id}/trace`);
  },

  createConversation: async (title?: string): Promise<ConversationListItem> => {
    return fetchApi<ConversationListItem>('/conversations', {
      method: 'POST',
      body: JSON.stringify({ title }),
    });
  },

  /** Remember the wrestler a conversation is spoken in ('none' clears it). */
  setConversationPersona: async (id: string, persona: string): Promise<ConversationListItem> => {
    return fetchApi<ConversationListItem>(`/conversations/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ persona }),
    });
  },

  deleteConversation: async (id: string): Promise<void> => {
    await fetchApi(`/conversations/${id}`, {
      method: 'DELETE',
    });
  },

  // Groups
  listGroups: async (): Promise<Group[]> => {
    return fetchApi<Group[]>('/groups');
  },

  getGroup: async (id: string): Promise<GroupDetail> => {
    return fetchApi<GroupDetail>(`/groups/${id}`);
  },

  createGroup: async (name: string, description?: string): Promise<Group> => {
    return fetchApi<Group>('/groups', {
      method: 'POST',
      body: JSON.stringify({ name, description }),
    });
  },

  updateGroup: async (id: string, name?: string, description?: string): Promise<Group> => {
    return fetchApi<Group>(`/groups/${id}`, {
      method: 'PATCH',
      body: JSON.stringify({ name, description }),
    });
  },

  deleteGroup: async (id: string): Promise<void> => {
    await fetchApi(`/groups/${id}`, {
      method: 'DELETE',
    });
  },

  // Group Members
  addGroupMember: async (groupId: string, userId: string): Promise<void> => {
    await fetchApi(`/groups/${groupId}/members`, {
      method: 'POST',
      body: JSON.stringify({ user_id: userId }),
    });
  },

  removeGroupMember: async (groupId: string, userId: string): Promise<void> => {
    await fetchApi(`/groups/${groupId}/members/${userId}`, {
      method: 'DELETE',
    });
  },

  updateMemberSettings: async (groupId: string, userId: string, sharingEnabled: boolean): Promise<void> => {
    await fetchApi(`/groups/${groupId}/members/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify({ sharing_enabled: sharingEnabled }),
    });
  },

  // Group Conversations
  listGroupConversations: async (groupId: string): Promise<GroupConversation[]> => {
    return fetchApi<GroupConversation[]>(`/groups/${groupId}/conversations`);
  },

  getGroupConversation: async (groupId: string, conversationId: string): Promise<GroupConversationDetail> => {
    return fetchApi<GroupConversationDetail>(`/groups/${groupId}/conversations/${conversationId}`);
  },

  createGroupConversation: async (groupId: string, title?: string): Promise<GroupConversation> => {
    return fetchApi<GroupConversation>(`/groups/${groupId}/conversations`, {
      method: 'POST',
      body: JSON.stringify({ title }),
    });
  },

  deleteGroupConversation: async (groupId: string, conversationId: string): Promise<void> => {
    await fetchApi(`/groups/${groupId}/conversations/${conversationId}`, {
      method: 'DELETE',
    });
  },

  // Events
  listEvents: async (groupId: string): Promise<ExtractedEvent[]> => {
    return fetchApi<ExtractedEvent[]>(`/groups/${groupId}/events`);
  },

  listUpcomingEvents: async (groupId: string): Promise<ExtractedEvent[]> => {
    return fetchApi<ExtractedEvent[]>(`/groups/${groupId}/events/upcoming`);
  },

  updateEvent: async (groupId: string, eventId: string, updates: Partial<ExtractedEvent>): Promise<ExtractedEvent> => {
    return fetchApi<ExtractedEvent>(`/groups/${groupId}/events/${eventId}`, {
      method: 'PATCH',
      body: JSON.stringify(updates),
    });
  },

  deleteEvent: async (groupId: string, eventId: string): Promise<void> => {
    await fetchApi(`/groups/${groupId}/events/${eventId}`, {
      method: 'DELETE',
    });
  },

  syncEvent: async (groupId: string, eventId: string): Promise<ExtractedEvent> => {
    return fetchApi<ExtractedEvent>(`/groups/${groupId}/events/${eventId}/sync`, {
      method: 'POST',
    });
  },

  // Summary & Social
  getGroupSummary: async (groupId: string): Promise<GroupSummary> => {
    return fetchApi<GroupSummary>(`/groups/${groupId}/summary`);
  },

  getSocialSuggestions: async (groupId: string): Promise<SocialSuggestion[]> => {
    return fetchApi<SocialSuggestion[]>(`/groups/${groupId}/social/suggestions`);
  },

  // User Management (Admin)
  listUsers: async (): Promise<Array<{
    id: string;
    email: string;
    is_active: boolean;
    is_verified: boolean;
    is_superuser: boolean;
    created_at: string;
  }>> => {
    return fetchApi('/auth/users');
  },

  // Search users (any authenticated user - for adding to groups)
  searchUsers: async (): Promise<Array<{
    id: string;
    email: string;
    is_active: boolean;
    is_verified: boolean;
  }>> => {
    return fetchApi('/auth/users/search');
  },

  createUser: async (email: string, password: string): Promise<{
    id: string;
    email: string;
    is_active: boolean;
    is_verified: boolean;
    is_superuser: boolean;
    created_at: string;
  }> => {
    return fetchApi('/auth/register', {
      method: 'POST',
      body: JSON.stringify({ email, password, is_superuser: false }),
    });
  },

  verifyUser: async (userId: string): Promise<void> => {
    await fetchApi(`/auth/users/${userId}/verify`, { method: 'POST' });
  },

  deactivateUser: async (userId: string): Promise<void> => {
    await fetchApi(`/auth/users/${userId}/deactivate`, { method: 'POST' });
  },

  deleteUser: async (userId: string): Promise<void> => {
    await fetchApi(`/auth/users/${userId}`, { method: 'DELETE' });
  },

  changePassword: async (currentPassword: string, newPassword: string): Promise<void> => {
    await fetchApi('/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
  },

  // Knowledge Graph
  getKnowledgeGraph: async (): Promise<GraphData> => {
    return fetchApi('/knowledge/graph');
  },

  askKnowledgeGraph: async (
    question: string,
    selectedNodeId: string | null,
    history: Array<{ question: string; answer: string }>,
  ): Promise<GraphAskResponse> => {
    return fetchApi('/knowledge/graph/ask', {
      method: 'POST',
      body: JSON.stringify({ question, selected_node_id: selectedNodeId, history }),
    });
  },

  clearKnowledgeGraph: async (): Promise<{ deleted_nodes: number }> => {
    return fetchApi('/knowledge/graph', { method: 'DELETE' });
  },

  // API Key Management
  getApiKeyStatus: async (): Promise<{
    has_api_key: boolean;
    message: string;
  }> => {
    return fetchApi('/auth/me/api-key/status');
  },

  setApiKey: async (apiKey: string): Promise<{
    has_api_key: boolean;
    message: string;
  }> => {
    return fetchApi('/auth/me/api-key', {
      method: 'PUT',
      body: JSON.stringify({ api_key: apiKey }),
    });
  },

  removeApiKey: async (): Promise<{
    has_api_key: boolean;
    message: string;
  }> => {
    return fetchApi('/auth/me/api-key', { method: 'DELETE' });
  },

  // Timezone Management
  getTimezone: async (): Promise<{
    timezone: string;
    message: string;
  }> => {
    return fetchApi('/auth/me/timezone');
  },

  setTimezone: async (timezone: string): Promise<{
    timezone: string;
    message: string;
  }> => {
    return fetchApi('/auth/me/timezone', {
      method: 'PUT',
      body: JSON.stringify({ timezone }),
    });
  },

  // Google Calendar
  getCalendarStatus: async (): Promise<{
    connected: boolean;
    email: string | null;
    calendar_enabled: boolean;
    selected_calendar_id: string | null;
    sync_confirmed_only: boolean;
  }> => {
    return fetchApi('/calendar/status');
  },

  connectCalendar: async (): Promise<{
    authorization_url: string;
  }> => {
    return fetchApi('/calendar/connect', { method: 'POST' });
  },

  disconnectCalendar: async (): Promise<void> => {
    await fetchApi('/calendar/disconnect', { method: 'POST' });
  },

  getCalendars: async (): Promise<Array<{
    id: string;
    name: string;
    is_primary: boolean;
  }>> => {
    return fetchApi('/calendar/calendars');
  },

  // Journal
  journalDays: async (month?: string): Promise<JournalDays> => {
    return fetchApi<JournalDays>(`/journal/days${month ? `?month=${month}` : ''}`);
  },

  journalEntries: async (date: string): Promise<JournalEntry[]> => {
    return fetchApi<JournalEntry[]>(`/journal/entries?date=${date}`);
  },

  createJournalEntry: async (body: string, date: string): Promise<JournalEntry> => {
    return fetchApi<JournalEntry>('/journal/entries', { method: 'POST', body: JSON.stringify({ body, date }) });
  },

  updateJournalEntry: async (id: string, body: string): Promise<JournalEntry> => {
    return fetchApi<JournalEntry>(`/journal/entries/${id}`, { method: 'PUT', body: JSON.stringify({ body }) });
  },

  deleteJournalEntry: async (id: string): Promise<void> => {
    await fetchApi(`/journal/entries/${id}`, { method: 'DELETE' });
  },

  retryJournalMemory: async (id: string): Promise<JournalEntry> => {
    return fetchApi<JournalEntry>(`/journal/entries/${id}/remember`, { method: 'POST' });
  },

  answerJournalSuggestion: async (entryId: string, suggestionId: string, answer: 'accept' | 'dismiss'): Promise<JournalEntry> => {
    return fetchApi<JournalEntry>(`/journal/entries/${entryId}/suggestions/${suggestionId}/${answer}`, { method: 'POST' });
  },

  journalChat: async (date: string): Promise<JournalMessage[]> => {
    return fetchApi<JournalMessage[]>(`/journal/chat?date=${date}`);
  },

  clearJournalChat: async (date: string): Promise<void> => {
    await fetchApi(`/journal/chat?date=${date}`, { method: 'DELETE' });
  },

  // Streams the journal agent's reply. A POST read with fetch (not EventSource), so the
  // message and the token travel in the body and a header, never in the URL.
  streamJournalChat: async (
    date: string,
    message: string,
    onEvent: (event: JournalStreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> => {
    const response = await fetch(`${API_BASE}/journal/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
      body: JSON.stringify({ date, message }),
      signal,
    });
    if (!response.ok || !response.body) {
      if (response.status === 401) useAuthStore.getState().logout();
      throw new ApiError(response.status, await response.text());
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut = buffer.indexOf('\n\n');
      while (cut !== -1) {
        const line = buffer.slice(0, cut).trim();
        buffer = buffer.slice(cut + 2);
        if (line.startsWith('data:')) {
          try {
            onEvent(JSON.parse(line.slice(5)) as JournalStreamEvent);
          } catch {
            // a malformed event is skipped; the final "response" event carries the whole reply
          }
        }
        cut = buffer.indexOf('\n\n');
      }
    }
  },

  // Recipes
  recipesStatus: async (): Promise<RecipesStatus> => fetchApi<RecipesStatus>('/recipes/status'),

  importCookbooks: async (file: unknown): Promise<ImportResult> =>
    fetchApi<ImportResult>('/recipes/cookbooks', { method: 'POST', body: JSON.stringify(file) }),

  searchRecipes: async (query: string, have: string[], category: string | null): Promise<RecipeCard[]> => {
    const params = new URLSearchParams();
    if (query.trim()) params.set('q', query.trim());
    if (have.length) params.set('have', have.join(','));
    if (category) params.set('category', category);
    return fetchApi<RecipeCard[]>(`/recipes/search?${params.toString()}`);
  },

  searchWebRecipes: async (query: string): Promise<RecipeCard[]> =>
    fetchApi<RecipeCard[]>('/recipes/web/search', { method: 'POST', body: JSON.stringify({ query }) }),

  importWebRecipe: async (url: string): Promise<RecipeCard[]> =>
    fetchApi<RecipeCard[]>('/recipes/web/import', { method: 'POST', body: JSON.stringify({ url }) }),

  savedRecipes: async (): Promise<RecipeCard[]> => fetchApi<RecipeCard[]>('/recipes/saved'),

  getRecipe: async (id: string): Promise<RecipeDetail> => fetchApi<RecipeDetail>(`/recipes/${id}`),

  keepRecipe: async (id: string): Promise<RecipeDetail> =>
    fetchApi<RecipeDetail>(`/recipes/${id}/saved`, { method: 'PUT' }),

  dropRecipe: async (id: string): Promise<void> => {
    await fetchApi(`/recipes/${id}/saved`, { method: 'DELETE' });
  },

  retryRecipePicture: async (id: string): Promise<RecipeDetail> =>
    fetchApi<RecipeDetail>(`/recipes/${id}/image`, { method: 'POST' }),

  // Scaling and unit conversion are computed by the server, in code; the browser only displays them.
  convertRecipe: async (
    id: string,
    scale: string,
    system: UnitSystem,
    units: Record<number, RecipeUnit>,
  ): Promise<{ ingredients: IngredientGroup[] }> =>
    fetchApi(`/recipes/${id}/convert`, { method: 'POST', body: JSON.stringify({ scale, system, units }) }),

  ingredientPhotoCredits: async (keys: string[]): Promise<PhotoCredit[]> =>
    fetchApi<PhotoCredit[]>(`/recipes/ingredient-photos/credits?keys=${encodeURIComponent(keys.join(','))}`),

  chatImageDetails: (id: string): Promise<ChatImageDetails> => fetchApi<ChatImageDetails>(`/chat-images/${id}`),

  // Pictures come from our own API with the Authorization header and are shown as blob: addresses,
  // so the token is never in a URL and the page never loads an image from another site.
  fetchImage: async (path: string): Promise<Blob | null> => {
    const response = await fetch(`${API_BASE}${path}`, { headers: getAuthHeaders() });
    if (response.status === 401) useAuthStore.getState().logout();
    return response.ok ? response.blob() : null;
  },

  // Streams a recipe pitch: tool activity, then the card. A POST read with fetch, like the journal's.
  streamRecipePitch: async (
    request: PitchRequest,
    onEvent: (event: RecipeStreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> => {
    const response = await fetch(`${API_BASE}/recipes/pitch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...getAuthHeaders() },
      body: JSON.stringify(request),
      signal,
    });
    if (!response.ok || !response.body) {
      if (response.status === 401) useAuthStore.getState().logout();
      throw new ApiError(response.status, await response.text());
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut = buffer.indexOf('\n\n');
      while (cut !== -1) {
        const line = buffer.slice(0, cut).trim();
        buffer = buffer.slice(cut + 2);
        if (line.startsWith('data:')) {
          try {
            onEvent(JSON.parse(line.slice(5)) as RecipeStreamEvent);
          } catch {
            // a malformed event is skipped; the final event carries the whole card
          }
        }
        cut = buffer.indexOf('\n\n');
      }
    }
  },

  // Scam Calls
  scamStatus: (): Promise<ScamStatus> => fetchApi<ScamStatus>('/scamcalls/status'),
  scamCalls: (): Promise<ScamCallSummary[]> => fetchApi<ScamCallSummary[]>('/scamcalls/calls'),
  scamCall: (id: string): Promise<ScamCallDetail> => fetchApi<ScamCallDetail>(`/scamcalls/calls/${id}`),
  createScamCall: (call: NewScamCall): Promise<ScamCallDetail> =>
    fetchApi<ScamCallDetail>('/scamcalls/calls', { method: 'POST', body: JSON.stringify(call) }),
  // Multipart upload: no JSON Content-Type, so the browser sets the form boundary itself.
  createScamCallFromVoicemail: async (audio: File, callerId?: string, calledAt?: string): Promise<ScamCallDetail> => {
    const form = new FormData();
    form.append('audio', audio);
    if (callerId) form.append('caller_id', callerId);
    if (calledAt) form.append('called_at', calledAt);
    const response = await fetch(`${API_BASE}/scamcalls/calls/voicemail`, {
      method: 'POST', headers: getAuthHeaders(), body: form,
    });
    if (!response.ok) {
      if (response.status === 401) useAuthStore.getState().logout();
      throw new ApiError(response.status, await response.text());
    }
    return response.json();
  },
  updateScamCall: (id: string, patch: ScamCallPatch): Promise<ScamCallDetail> =>
    fetchApi<ScamCallDetail>(`/scamcalls/calls/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  deleteScamCall: async (id: string): Promise<void> => {
    await fetchApi(`/scamcalls/calls/${id}`, { method: 'DELETE' });
  },
  addScamItem: (callId: string, kind: ItemKind, value: string, role: ItemRole = 'mentioned'): Promise<ScamCallDetail> =>
    fetchApi<ScamCallDetail>(`/scamcalls/calls/${callId}/items`, { method: 'POST', body: JSON.stringify({ kind, value, role }) }),
  deleteScamItem: async (itemId: string): Promise<void> => {
    await fetchApi(`/scamcalls/items/${itemId}`, { method: 'DELETE' });
  },
  lookUpScamItem: (itemId: string): Promise<ScamCallDetail> =>
    fetchApi<ScamCallDetail>(`/scamcalls/items/${itemId}/lookup`, { method: 'POST' }),
  peopleSearchScamItem: (itemId: string): Promise<ScamCallDetail> =>
    fetchApi<ScamCallDetail>(`/scamcalls/items/${itemId}/people-search`, {
      method: 'POST', body: JSON.stringify({ acknowledge_spoofing: true }),
    }),
  shareScamItem: (itemId: string, share: boolean): Promise<ScamCallDetail> =>
    fetchApi<ScamCallDetail>(`/scamcalls/items/${itemId}/share`, { method: share ? 'PUT' : 'DELETE' }),
  scamSharedList: (): Promise<SharedEntry[]> => fetchApi<SharedEntry[]>('/scamcalls/shared'),
  reviewScamShared: (id: string, status: SharedStatus): Promise<SharedEntry> =>
    fetchApi<SharedEntry>(`/scamcalls/shared/${id}/status`, { method: 'PUT', body: JSON.stringify({ status }) }),
  setScamLookupInReport: (lookupId: string, inReport: boolean): Promise<ScamCallDetail> =>
    fetchApi<ScamCallDetail>(`/scamcalls/lookups/${lookupId}/in-report`, {
      method: 'PUT', body: JSON.stringify({ in_report: inReport }),
    }),

  // Deep Research
  createResearch: async (question: string, depth: 1 | 2 | 3 = 1, persona?: string | null): Promise<ResearchListItem> => {
    return fetchApi<ResearchListItem>('/research', {
      method: 'POST',
      body: JSON.stringify({ question, depth, persona: persona && persona !== 'none' ? persona : undefined }),
    });
  },

  listResearch: async (): Promise<ResearchListItem[]> => {
    return fetchApi<ResearchListItem[]>('/research');
  },

  getResearch: async (id: string): Promise<ResearchDetail> => {
    return fetchApi<ResearchDetail>(`/research/${id}`);
  },

  deleteResearch: async (id: string): Promise<void> => {
    await fetchApi(`/research/${id}`, { method: 'DELETE' });
  },

  cancelResearch: async (id: string): Promise<ResearchListItem> => {
    return fetchApi<ResearchListItem>(`/research/${id}/cancel`, { method: 'POST' });
  },

  narrateResearch: async (id: string): Promise<{ status: string; bytes: number; voice: string }> => {
    return fetchApi(`/research/${id}/narrate`, { method: 'POST' });
  },

  /** <img>/<audio> can't send headers, so these carry the token as a query param. */
  researchFigureUrl: (id: string, ordinal: number): string => {
    const token = useAuthStore.getState().token ?? '';
    return `${API_BASE}/research/${id}/figures/${ordinal}?token=${encodeURIComponent(token)}`;
  },

  researchAudioUrl: (id: string): string => {
    const token = useAuthStore.getState().token ?? '';
    return `${API_BASE}/research/${id}/audio?token=${encodeURIComponent(token)}`;
  },

  // Evals (superuser)
  evals: {
    suites: () => fetchApi<EvalSuite[]>('/evals/suites'),
    runs: (suite?: string) => fetchApi<EvalRunItem[]>(`/evals/runs${suite ? `?suite=${encodeURIComponent(suite)}` : ''}`),
    run: (id: string) => fetchApi<EvalRunDetail>(`/evals/runs/${id}`),
    cases: (runId: string) => fetchApi<EvalCaseRow[]>(`/evals/runs/${runId}/cases`),
    caseResult: (id: string) => fetchApi<EvalCaseDetail>(`/evals/cases/${id}`),
    start: (body: { suite?: string; conversation_ids?: string[]; rubrics?: string[]; judge: string; repeats?: number; concurrency?: number; case_ids?: string[] }) =>
      fetchApi<{ id: string; status: string }>('/evals/runs', { method: 'POST', body: JSON.stringify(body) }),
    compare: (a: string, b: string) => fetchApi<RunComparison>(`/evals/compare?a=${a}&b=${b}`),
    setLabel: (resultId: string, rubric: string, passed: boolean | null, note = '') =>
      fetchApi<{ labels: HumanLabels }>(`/evals/cases/${resultId}/labels/${encodeURIComponent(rubric)}`, { method: 'PUT', body: JSON.stringify({ passed, note }) }),
    calibration: () => fetchApi<CalibrationReport>('/evals/calibration'),
    graph: () => fetchApi<FsmTopology>('/evals/graph'),
    conversations: () => fetchApi<TracedConversation[]>('/evals/conversations'),
    conversationTraces: (id: string) => fetchApi<ConversationTrace[]>(`/evals/traces/conversation/${id}`),
    reviewQueue: (q: { show: ReviewShow; order: ReviewOrder; source?: string; mode?: string; sinceDays?: number }) => {
      const params = new URLSearchParams({ show: q.show, order: q.order, since_days: String(q.sinceDays ?? 30) });
      if (q.source) params.set('source', q.source);
      if (q.mode) params.set('mode', q.mode);
      return fetchApi<ReviewQueue>(`/evals/review/queue?${params}`);
    },
    reviewSummary: () => fetchApi<ReviewSummary>('/evals/review/summary'),
    reviewUnit: (id: string) => fetchApi<ReviewUnit>(`/evals/review/unit?id=${encodeURIComponent(id)}`),
    saveReview: (id: string, body: { passed: boolean | null; note: string; failure_modes: string[]; first_bad_trace_id: string | null }) =>
      fetchApi<{ review: TraceReview | null }>(`/evals/review/unit?id=${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(body) }),
    draftCase: (id: string) => fetchApi<DraftCase>(`/evals/review/unit/case?id=${encodeURIComponent(id)}`),
    reviewChecks: (mode: string) => fetchApi<CheckAgreement>(`/evals/review/checks?mode=${encodeURIComponent(mode)}`),
    renameFailureMode: (old: string, next: string) =>
      fetchApi<{ old: string; new: string; changed: number }>('/evals/review/modes/rename', { method: 'POST', body: JSON.stringify({ old, new: next }) }),
  },

  updateCalendarSettings: async (settings: {
    calendar_enabled?: boolean;
    selected_calendar_id?: string | null;
    sync_confirmed_only?: boolean;
  }): Promise<void> => {
    await fetchApi('/calendar/settings', {
      method: 'PATCH',
      body: JSON.stringify(settings),
    });
  },
};

export { ApiError };
