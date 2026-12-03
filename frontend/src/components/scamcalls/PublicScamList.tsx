import { useEffect, useState } from 'react';
import type { PublicEntry } from '../../types/scamcalls';

const KIND = { phone: 'Phone number', website: 'Website', email: 'Email address', company: '', person: '', payment: '' };

/** The public page (/scam-list): approved entries only, no sign-in, no account details. */
export function PublicScamList() {
  const [rows, setRows] = useState<PublicEntry[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [q, setQ] = useState('');

  useEffect(() => {
    fetch('/api/v1/public/scam-list')
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then(setRows)
      .catch(() => setFailed(true));
  }, []);

  const needle = q.replace(/[^\p{L}\p{N}.@]/gu, '').toLowerCase();
  const shown = (rows ?? []).filter((r) => !needle || r.display.replace(/[^\p{L}\p{N}.@]/gu, '').toLowerCase().includes(needle));

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-900 text-slate-900 dark:text-slate-100">
      <div className="max-w-3xl mx-auto px-4 py-10 space-y-6">
        <header className="space-y-2">
          <h1 className="text-3xl font-semibold">Reported scam numbers and sites</h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            Callback numbers, websites and email addresses that scam callers gave out, reported by this site's users and
            reviewed before being listed. These are numbers the scammers asked people to call, not the caller ID that
            showed on the phone: caller IDs are usually faked with someone else's number, so they are never listed here.
          </p>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            Got a call? Don't call back or pay. Report it at{' '}
            <a className="text-blue-600 dark:text-blue-400 hover:underline" href="https://reportfraud.ftc.gov/" target="_blank" rel="noopener noreferrer">reportfraud.ftc.gov</a>
            {' '}and forward the number to 7726.
          </p>
        </header>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search a number, site or email"
          className="w-full rounded-md border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-3 py-2" aria-label="Search" />
        {failed && <p className="text-sm text-red-600">The list could not be loaded.</p>}
        {rows !== null && shown.length === 0 && <p className="text-sm text-slate-500">{rows.length ? 'No match on the list.' : 'Nothing listed yet.'}</p>}
        <ul className="divide-y divide-slate-200 dark:divide-slate-700">
          {shown.map((r) => (
            <li key={`${r.kind}:${r.display}`} className="py-3 flex flex-wrap items-baseline justify-between gap-2">
              <span>
                <span className="block text-xs uppercase tracking-wide text-slate-500">{KIND[r.kind]}</span>
                <span className="font-medium break-all">{r.display}</span>
              </span>
              <span className="text-xs text-slate-500">
                reported by {r.accounts} {r.accounts === 1 ? 'person' : 'people'}
                {r.last_shared && ` · last ${new Date(r.last_shared).toLocaleDateString()}`}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
