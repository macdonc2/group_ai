import { ShieldCheck, EyeOff, Undo2 } from 'lucide-react';
import { useScamStore } from '../../stores/scamStore';
import { useAuthStore } from '../../stores/authStore';
import type { SharedStatus } from '../../types/scamcalls';

const KIND = { phone: 'Phone', website: 'Website', email: 'Email', company: 'Company', person: 'Name', payment: 'Payment' };
const STATUS_WORDS: Record<SharedStatus, string> = { pending: 'Accounts only', approved: 'Public', hidden: 'Hidden' };

/** The shared scam list: numbers, sites and emails scammers gave out, across every account. */
export function SharedList() {
  const shared = useScamStore((s) => s.shared);
  const review = useScamStore((s) => s.review);
  const busy = useScamStore((s) => s.busy);
  const admin = useAuthStore((s) => s.user?.is_superuser);

  return (
    <div className="space-y-4">
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold">Shared scam list</h1>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Callback numbers, websites and email addresses that scammers gave out, shared from logged calls. Caller IDs,
          names, companies and people-search results are never on this list. Entries an admin approves also appear on
          the public page at <a className="text-blue-600 dark:text-blue-400 hover:underline" href="/scam-list" target="_blank" rel="noopener">/scam-list</a>.
        </p>
      </header>
      {busy === 'list' && <p className="text-sm text-slate-500">Loading…</p>}
      {busy !== 'list' && shared.length === 0 && (
        <p className="text-sm text-slate-500">Nothing shared yet. Open a call and use “Add to the shared scam list” on a callback number, site or email.</p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-slate-500 border-b border-slate-200 dark:border-slate-700">
              <th className="py-2 pr-3">Kind</th><th className="py-2 pr-3">Value</th>
              <th className="py-2 pr-3">Accounts</th><th className="py-2 pr-3">Last shared</th><th className="py-2 pr-3">Visibility</th>
              {admin && <th className="py-2">Review</th>}
            </tr>
          </thead>
          <tbody>
            {shared.map((e) => (
              <tr key={e.id} className="border-b border-slate-100 dark:border-slate-800 align-top">
                <td className="py-2 pr-3 text-slate-500">{KIND[e.kind]}</td>
                <td className="py-2 pr-3 font-medium break-all">{e.display}{e.shared_by_me && <span className="block text-[11px] font-normal text-emerald-600">you shared</span>}</td>
                <td className="py-2 pr-3">{e.accounts}</td>
                <td className="py-2 pr-3 text-slate-500">{e.last_shared ? new Date(e.last_shared).toLocaleDateString() : '—'}</td>
                <td className="py-2 pr-3">{STATUS_WORDS[e.status]}</td>
                {admin && (
                  <td className="py-2 whitespace-nowrap space-x-1">
                    {e.status !== 'approved' && (
                      <button type="button" disabled={busy === `review:${e.id}`} onClick={() => void review(e.id, 'approved')}
                        className="inline-flex items-center gap-1 rounded border border-emerald-500 text-emerald-700 dark:text-emerald-400 px-2 py-0.5 text-xs">
                        <ShieldCheck size={12} /> Make public</button>
                    )}
                    {e.status !== 'hidden' && (
                      <button type="button" disabled={busy === `review:${e.id}`} onClick={() => void review(e.id, 'hidden')}
                        className="inline-flex items-center gap-1 rounded border border-red-400 text-red-700 dark:text-red-400 px-2 py-0.5 text-xs">
                        <EyeOff size={12} /> Hide</button>
                    )}
                    {e.status !== 'pending' && (
                      <button type="button" disabled={busy === `review:${e.id}`} onClick={() => void review(e.id, 'pending')}
                        className="inline-flex items-center gap-1 rounded border border-slate-300 dark:border-slate-600 px-2 py-0.5 text-xs">
                        <Undo2 size={12} /> Accounts only</button>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {admin && (
        <p className="text-xs text-slate-500">
          Before making an entry public, check it is something a scammer controls (look it up, check its complaint
          history). A hidden entry stays hidden even if someone shares it again.
        </p>
      )}
    </div>
  );
}
