import { create } from 'zustand';
import { api } from '../lib/api';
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

/** The server's own words for a failed request ("detail" in FastAPI's error body). */
export function errorText(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  try {
    const body = JSON.parse(raw);
    if (typeof body.detail === 'string') return body.detail;
    if (Array.isArray(body.detail)) return body.detail.map((d: { msg?: string }) => d.msg ?? '').join('; ');
  } catch {
    // not JSON: use the text as it is
  }
  return raw || 'Something went wrong.';
}

interface ScamState {
  status: ScamStatus | null;
  calls: ScamCallSummary[];
  openId: string | null;           // null = the new-call form
  showList: boolean;               // the shared scam list instead of a call
  shared: SharedEntry[];
  call: ScamCallDetail | null;
  busy: string | null;             // what is running: 'save', 'lookup:<item id>', 'people:<item id>', …
  error: string | null;
  init: () => Promise<void>;
  open: (id: string | null) => Promise<void>;
  create: (call: NewScamCall) => Promise<void>;
  createFromVoicemail: (audio: File, callerId?: string, calledAt?: string) => Promise<void>;
  update: (patch: ScamCallPatch) => Promise<void>;
  remove: (id: string) => Promise<void>;
  addItem: (kind: ItemKind, value: string, role?: ItemRole) => Promise<boolean>;
  removeItem: (itemId: string) => Promise<void>;
  lookUp: (itemId: string) => Promise<void>;
  peopleSearch: (itemId: string) => Promise<void>;
  setInReport: (lookupId: string, inReport: boolean) => Promise<void>;
  share: (itemId: string, share: boolean) => Promise<void>;
  openList: () => Promise<void>;
  review: (id: string, status: SharedStatus) => Promise<void>;
  dismiss: () => void;
}

export const useScamStore = create<ScamState>((set, get) => {
  /** Run one request with a busy marker; a returned call replaces the open one. */
  async function run(busy: string, work: () => Promise<ScamCallDetail | void>): Promise<boolean> {
    set({ busy, error: null });
    try {
      const call = await work();
      if (call) set({ call, openId: call.id });
      return true;
    } catch (err) {
      set({ error: errorText(err) });
      return false;
    } finally {
      set({ busy: null });
    }
  }

  async function refreshList() {
    try {
      const [calls, status] = await Promise.all([api.scamCalls(), api.scamStatus()]);
      set({ calls, status });
    } catch (err) {
      set({ error: errorText(err) });
    }
  }

  return {
    status: null,
    calls: [],
    openId: null,
    showList: false,
    shared: [],
    call: null,
    busy: null,
    error: null,

    init: refreshList,

    open: async (id) => {
      set({ showList: false });
      if (id === null) {
        set({ openId: null, call: null, error: null });
        return;
      }
      await run('open', () => api.scamCall(id));
    },

    create: async (call) => {
      if (await run('save', () => api.createScamCall(call))) await refreshList();
    },

    createFromVoicemail: async (audio, callerId, calledAt) => {
      if (await run('save', () => api.createScamCallFromVoicemail(audio, callerId, calledAt))) await refreshList();
    },

    update: async (patch) => {
      const id = get().openId;
      if (id && (await run('update', () => api.updateScamCall(id, patch)))) await refreshList();
    },

    remove: async (id) => {
      if (await run('delete', () => api.deleteScamCall(id))) {
        set({ openId: null, call: null });
        await refreshList();
      }
    },

    addItem: async (kind, value, role = 'mentioned') => {
      const id = get().openId;
      if (!id) return false;
      const ok = await run('add', () => api.addScamItem(id, kind, value, role));
      if (ok) await refreshList();
      return ok;
    },

    removeItem: async (itemId) => {
      const id = get().openId;
      if (!id) return;
      await run(`remove:${itemId}`, async () => {
        await api.deleteScamItem(itemId);
        return api.scamCall(id);
      });
      await refreshList();
    },

    lookUp: async (itemId) => {
      await run(`lookup:${itemId}`, () => api.lookUpScamItem(itemId));
    },

    peopleSearch: async (itemId) => {
      await run(`people:${itemId}`, () => api.peopleSearchScamItem(itemId));
      await refreshList();
    },

    setInReport: async (lookupId, inReport) => {
      await run(`tick:${lookupId}`, () => api.setScamLookupInReport(lookupId, inReport));
    },

    share: async (itemId, share) => {
      await run(`share:${itemId}`, () => api.shareScamItem(itemId, share));
    },

    openList: async () => {
      set({ showList: true, openId: null, call: null });
      await run('list', async () => {
        set({ shared: await api.scamSharedList() });
      });
    },

    review: async (id, status) => {
      await run(`review:${id}`, async () => {
        const entry = await api.reviewScamShared(id, status);
        set({ shared: get().shared.map((e) => (e.id === id ? entry : e)) });
      });
    },

    dismiss: () => set({ error: null }),
  };
});
