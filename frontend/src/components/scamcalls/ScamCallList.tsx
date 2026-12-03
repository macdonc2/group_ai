import { ListChecks, PhoneIncoming, Plus } from 'lucide-react';
import { useScamStore } from '../../stores/scamStore';

interface ScamCallListProps {
  onSelect?: () => void;
}

/** Sidebar: the calls logged so far, newest first. */
export function ScamCallList({ onSelect }: ScamCallListProps) {
  const calls = useScamStore((s) => s.calls);
  const openId = useScamStore((s) => s.openId);
  const open = useScamStore((s) => s.open);
  const openList = useScamStore((s) => s.openList);
  const showList = useScamStore((s) => s.showList);

  return (
    <div className="flex flex-col h-full">
      <div className="p-4 border-b border-slate-200 dark:border-slate-700 space-y-2">
        <button type="button" onClick={() => { void open(null); onSelect?.(); }}
          className="w-full inline-flex items-center justify-center gap-2 rounded-md bg-blue-600 hover:bg-blue-700 text-white px-3 py-2 text-sm font-medium">
          <Plus size={16} /> Log a call
        </button>
        <button type="button" onClick={() => { void openList(); onSelect?.(); }} aria-current={showList}
          className={`w-full inline-flex items-center justify-center gap-2 rounded-md border px-3 py-1.5 text-sm ${
            showList ? 'border-blue-600 text-blue-600 dark:text-blue-400' : 'border-slate-300 dark:border-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800'}`}>
          <ListChecks size={16} /> Shared scam list
        </button>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          {calls.length === 0 ? 'Calls you log show up here.' : `${calls.length} ${calls.length === 1 ? 'call' : 'calls'} logged`}
        </p>
      </div>
      <ul className="flex-1 overflow-y-auto p-2 space-y-0.5">
        {calls.map((c) => (
          <li key={c.id}>
            <button type="button" aria-current={openId === c.id}
              onClick={() => { void open(c.id); onSelect?.(); }}
              className={`w-full text-left flex items-start gap-2 rounded-md px-2 py-2 hover:bg-slate-100 dark:hover:bg-slate-800 ${
                openId === c.id ? 'bg-slate-100 dark:bg-slate-800' : ''}`}>
              <PhoneIncoming size={15} className="mt-0.5 shrink-0 text-slate-400" />
              <span className="min-w-0">
                <span className="block text-sm font-medium truncate">{c.caller_id ?? 'Unknown caller'}</span>
                <span className="block text-xs text-slate-500 dark:text-slate-400 truncate">
                  {new Date(c.called_at ?? c.created_at).toLocaleDateString()}
                  {c.claimed_to_be ? ` · ${c.claimed_to_be}` : ''} · {c.item_count} {c.item_count === 1 ? 'item' : 'items'}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
