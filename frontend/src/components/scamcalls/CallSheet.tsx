import { useState } from 'react';
import { Check, Copy, ExternalLink, Loader2, Megaphone, Search, Trash2, UserSearch, X } from 'lucide-react';
import { useScamStore } from '../../stores/scamStore';
import type { CallType, ItemKind, ItemRole, ScamItem, ScamLookup, ScamReport } from '../../types/scamcalls';

const KIND_WORDS: Record<ItemKind, string> = {
  phone: 'Phone', company: 'Company', person: 'Name', website: 'Website', email: 'Email', payment: 'Payment',
};
const ROLE_WORDS: Record<ItemRole, string> = { caller_id: 'caller ID', callback: 'callback number', mentioned: 'mentioned' };
const ORIGIN_WORDS = { form: 'you typed it', pattern: 'found in the text', model: 'found by the model (quote checked)' };
const PROVIDER_WORDS: Record<string, string> = {
  twilio_line_type: 'Carrier and line type (Twilio)',
  fcc_complaints: 'FCC complaints',
  web_mentions: 'Web mentions',
  website: 'Domain registration and host',
  companies: 'Company registry',
  reverse_phone: 'Reverse-phone lookup (people-search)',
};

const card = 'rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900';
const field = 'w-full rounded-md border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-2 py-1.5 text-sm';

function LookupBlock({ lookup }: { lookup: ScamLookup }) {
  const setInReport = useScamStore((s) => s.setInReport);
  const busy = useScamStore((s) => s.busy);
  const tone = lookup.people
    ? 'border-amber-300 dark:border-amber-700 bg-amber-50 dark:bg-amber-950/30'
    : 'border-slate-200 dark:border-slate-700';
  return (
    <div className={`rounded-md border ${tone} p-3 text-sm`}>
      <div className="flex items-start justify-between gap-3">
        <p className="font-medium text-xs uppercase tracking-wide text-slate-500 dark:text-slate-400">
          {PROVIDER_WORDS[lookup.provider] ?? lookup.provider}
          {lookup.cost_usd > 0 && <span className="normal-case tracking-normal"> · ${lookup.cost_usd.toFixed(3)}</span>}
        </p>
        {lookup.status === 'ok' && (
          <label className="flex items-center gap-1.5 text-xs whitespace-nowrap cursor-pointer">
            <input type="checkbox" checked={lookup.in_report} disabled={busy === `tick:${lookup.id}`}
              onChange={(e) => void setInReport(lookup.id, e.target.checked)} />
            In reports
          </label>
        )}
      </div>
      {lookup.people && (
        <p className="text-xs text-amber-800 dark:text-amber-300 mt-1">
          Unverified lead. The person or business named may have nothing to do with the scam. Do not contact them;
          leave it to the agencies.
        </p>
      )}
      <ul className="mt-1.5 space-y-0.5">
        {lookup.lines.map((line, i) => <li key={i}>{line}</li>)}
      </ul>
      {lookup.links.length > 0 && (
        <ul className="mt-2 space-y-0.5">
          {lookup.links.map((link) => (
            <li key={link.url} className="truncate">
              <a href={link.url} target="_blank" rel="noopener noreferrer nofollow"
                className="inline-flex items-center gap-1 text-blue-600 dark:text-blue-400 hover:underline text-xs">
                <ExternalLink size={11} /> {link.title || link.url}
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function PeopleSearch({ item }: { item: ScamItem }) {
  const peopleSearch = useScamStore((s) => s.peopleSearch);
  const status = useScamStore((s) => s.status);
  const busy = useScamStore((s) => s.busy);
  const [asking, setAsking] = useState(false);
  const [understood, setUnderstood] = useState(false);

  if (item.people_search_blocked) {
    return item.kind === 'phone' ? (
      <p className="text-xs text-slate-500 dark:text-slate-400">No people-search: {item.people_search_blocked}</p>
    ) : null;
  }
  if (!status?.people_search) {
    return <p className="text-xs text-slate-500">Reverse-phone lookup is not set up on this server.</p>;
  }
  const left = status.people_searches_per_day - status.people_searches_today;
  const running = busy === `people:${item.id}`;
  if (!asking) {
    return (
      <button type="button" onClick={() => setAsking(true)} disabled={left <= 0}
        className="inline-flex items-center gap-1.5 rounded-md border border-amber-400 text-amber-800 dark:text-amber-300 px-2.5 py-1 text-xs hover:bg-amber-50 dark:hover:bg-amber-950/40 disabled:opacity-50">
        <UserSearch size={13} /> Who is this number registered to? ({left} left today, about 7¢)
      </button>
    );
  }
  return (
    <div className="rounded-md border border-amber-400 bg-amber-50 dark:bg-amber-950/40 p-3 text-xs space-y-2">
      <p>
        This looks up who {item.display} is registered to. Scammers often use numbers that belong to someone else
        (hijacked, recycled or spoofed), so the name may belong to another victim. Only the name, person or business,
        and city/state are kept. The lookup is logged.
      </p>
      <label className="flex items-start gap-2 cursor-pointer">
        <input type="checkbox" checked={understood} onChange={(e) => setUnderstood(e.target.checked)} className="mt-0.5" />
        I understand the result is an unverified lead for the agencies, and I will not contact or publish the person it names.
      </label>
      <div className="flex gap-2">
        <button type="button" disabled={!understood || running}
          onClick={() => void peopleSearch(item.id).then(() => setAsking(false))}
          className="inline-flex items-center gap-1.5 rounded-md bg-amber-600 hover:bg-amber-700 disabled:opacity-50 text-white px-2.5 py-1">
          {running && <Loader2 size={12} className="animate-spin" />} Run the lookup
        </button>
        <button type="button" onClick={() => setAsking(false)} className="px-2.5 py-1 hover:underline">Cancel</button>
      </div>
    </div>
  );
}

function ShareControl({ item }: { item: ScamItem }) {
  const share = useScamStore((s) => s.share);
  const busy = useScamStore((s) => s.busy);
  const others = item.on_list ? item.on_list.accounts - (item.shared_by_me ? 1 : 0) : 0;
  if (item.share_blocked) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <button type="button" disabled={busy === `share:${item.id}`} onClick={() => void share(item.id, !item.shared_by_me)}
        className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-1 disabled:opacity-50 ${
          item.shared_by_me
            ? 'border-emerald-500 text-emerald-700 dark:text-emerald-400'
            : 'border-slate-300 dark:border-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800'}`}>
        <Megaphone size={13} /> {item.shared_by_me ? 'On the shared scam list (click to withdraw)' : 'Add to the shared scam list'}
      </button>
      {others > 0 && (
        <span className="text-amber-700 dark:text-amber-400 font-medium">
          {others} other {others === 1 ? 'account has' : 'accounts have'} reported this
        </span>
      )}
      {item.on_list?.status === 'approved' && <span className="text-slate-500">· on the public list</span>}
    </div>
  );
}

function ItemCard({ item }: { item: ScamItem }) {
  const lookUp = useScamStore((s) => s.lookUp);
  const removeItem = useScamStore((s) => s.removeItem);
  const busy = useScamStore((s) => s.busy);
  const looking = busy === `lookup:${item.id}`;
  const basic = item.lookups.filter((l) => !l.people);
  const leads = item.lookups.filter((l) => l.people);
  return (
    <li className={`${card} p-4 space-y-3`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[11px] uppercase tracking-wide text-slate-500 dark:text-slate-400">
            {KIND_WORDS[item.kind]}{item.kind === 'phone' && ` · ${ROLE_WORDS[item.role]}`} · {ORIGIN_WORDS[item.origin]}
          </p>
          <p className="font-semibold break-all">{item.display}</p>
          {item.quote && item.origin !== 'form' && (
            <p className="text-xs text-slate-500 dark:text-slate-400 italic mt-0.5">“{item.quote}”</p>
          )}
        </div>
        <div className="flex gap-1.5">
          {item.can_look_up && (
            <button type="button" onClick={() => void lookUp(item.id)} disabled={looking}
              className="inline-flex items-center gap-1.5 rounded-md bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white px-2.5 py-1 text-xs">
              {looking ? <Loader2 size={13} className="animate-spin" /> : <Search size={13} />}
              {basic.length ? 'Look up again' : 'Look up'}
            </button>
          )}
          <button type="button" aria-label={`Remove ${item.display}`} onClick={() => void removeItem(item.id)}
            className="rounded-md p-1 text-slate-400 hover:text-red-600"><Trash2 size={14} /></button>
        </div>
      </div>
      {basic.map((l) => <LookupBlock key={l.id} lookup={l} />)}
      {leads.map((l) => <LookupBlock key={l.id} lookup={l} />)}
      <ShareControl item={item} />
      <PeopleSearch item={item} />
    </li>
  );
}

function AddItem() {
  const addItem = useScamStore((s) => s.addItem);
  const busy = useScamStore((s) => s.busy);
  const [kind, setKind] = useState<ItemKind>('phone');
  const [role, setRole] = useState<ItemRole>('callback');
  const [value, setValue] = useState('');
  return (
    <form className="flex flex-wrap gap-2 items-center"
      onSubmit={async (e) => {
        e.preventDefault();
        if (value.trim() && (await addItem(kind, value.trim(), kind === 'phone' ? role : 'mentioned'))) setValue('');
      }}>
      <select className={`${field} w-32`} value={kind} onChange={(e) => setKind(e.target.value as ItemKind)} aria-label="Kind">
        {Object.entries(KIND_WORDS).map(([k, w]) => <option key={k} value={k}>{w}</option>)}
      </select>
      {kind === 'phone' && (
        <select className={`${field} w-44`} value={role} onChange={(e) => setRole(e.target.value as ItemRole)} aria-label="Role">
          <option value="callback">Callback number</option>
          <option value="mentioned">Mentioned</option>
          <option value="caller_id">Caller ID</option>
        </select>
      )}
      <input className={`${field} flex-1 min-w-48`} value={value} onChange={(e) => setValue(e.target.value)}
        placeholder="Add something they gave you" aria-label="Value" />
      <button type="submit" disabled={busy === 'add' || !value.trim()}
        className="rounded-md border border-slate-300 dark:border-slate-600 px-3 py-1.5 text-sm hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-50">
        Add
      </button>
    </form>
  );
}

function ReportCard({ report }: { report: ScamReport }) {
  const [copied, setCopied] = useState(false);
  const isLink = report.where.startsWith('http');
  return (
    <li className={`${card} p-4 space-y-2`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="font-semibold text-sm">{report.title}</h4>
        <div className="flex gap-2">
          {isLink && (
            <a href={report.where} target="_blank" rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-xs text-blue-600 dark:text-blue-400 hover:underline">
              <ExternalLink size={12} /> Open the form
            </a>
          )}
          <button type="button"
            onClick={() => void navigator.clipboard.writeText(report.body).then(() => {
              setCopied(true);
              setTimeout(() => setCopied(false), 1500);
            })}
            className="inline-flex items-center gap-1 rounded-md border border-slate-300 dark:border-slate-600 px-2 py-0.5 text-xs hover:bg-slate-100 dark:hover:bg-slate-800">
            {copied ? <Check size={12} /> : <Copy size={12} />} {copied ? 'Copied' : 'Copy text'}
          </button>
        </div>
      </div>
      <p className="text-xs text-slate-500 dark:text-slate-400">{report.how}{!isLink && ` Where: ${report.where}.`}</p>
      <pre className="whitespace-pre-wrap text-xs bg-slate-50 dark:bg-slate-800 rounded-md p-3 max-h-64 overflow-y-auto font-mono">{report.body}</pre>
    </li>
  );
}

function CallFacts() {
  const call = useScamStore((s) => s.call)!;
  const update = useScamStore((s) => s.update);
  const [claimed, setClaimed] = useState(call.claimed_to_be ?? '');
  const [askedFor, setAskedFor] = useState(call.asked_for ?? '');
  const [moneyLost, setMoneyLost] = useState(call.money_lost ?? '');
  const [callType, setCallType] = useState<CallType>(call.call_type);
  const dirty = claimed !== (call.claimed_to_be ?? '') || askedFor !== (call.asked_for ?? '')
    || moneyLost !== (call.money_lost ?? '') || callType !== call.call_type;
  const s = call.suggestions;
  return (
    <section className={`${card} p-4 space-y-3`}>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-xs">Who they claimed to be
          <input className={field} value={claimed} onChange={(e) => setClaimed(e.target.value)} /></label>
        <label className="text-xs">What they asked for
          <input className={field} value={askedFor} onChange={(e) => setAskedFor(e.target.value)} /></label>
        <label className="text-xs">Live or recorded
          <select className={field} value={callType} onChange={(e) => setCallType(e.target.value as CallType)}>
            <option value="unknown">Not sure</option><option value="live">Live person</option><option value="recorded">Recording</option>
          </select></label>
        <label className="text-xs">Money lost
          <input className={field} value={moneyLost} onChange={(e) => setMoneyLost(e.target.value)} placeholder="none" /></label>
      </div>
      {s.model && (s.claimed_to_be || s.asked_for) && (
        <p className="text-[11px] text-slate-500">
          Empty fields were filled from {s.model}'s reading of the text. Check them; they are suggestions.
        </p>
      )}
      {s.note && <p className="text-xs text-amber-700 dark:text-amber-400">{s.note}</p>}
      {s.dropped && s.dropped.length > 0 && (
        <details className="text-xs text-slate-500">
          <summary className="cursor-pointer">{s.dropped.length} thing(s) the model named were not kept: their quotes were not in the text</summary>
          <ul className="mt-1 list-disc pl-5">{s.dropped.map((d, i) => <li key={i}>{d.kind}: {d.value} ({d.why})</li>)}</ul>
        </details>
      )}
      {dirty && (
        <button type="button" onClick={() => void update({ claimed_to_be: claimed, asked_for: askedFor, money_lost: moneyLost, call_type: callType })}
          className="rounded-md bg-blue-600 hover:bg-blue-700 text-white px-3 py-1.5 text-sm">Save changes</button>
      )}
      {call.text && (
        <details className="text-sm">
          <summary className="cursor-pointer text-xs text-slate-500">{call.entered_by === 'voicemail' ? 'Voicemail transcript' : 'Notes'}</summary>
          <p className="whitespace-pre-wrap mt-2">{call.text}</p>
        </details>
      )}
    </section>
  );
}

/** One call: its facts, what the caller gave away with lookups, and the reports to file. */
export function CallSheet() {
  const call = useScamStore((s) => s.call);
  const remove = useScamStore((s) => s.remove);
  const open = useScamStore((s) => s.open);
  if (!call) return null;
  const when = call.called_at ? new Date(call.called_at).toLocaleString() : 'time not recorded';
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold">{call.caller_id ?? 'Unknown caller'}</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            {when}{call.claimed_to_be && ` · claimed to be ${call.claimed_to_be}`}
            {call.cost_usd > 0 && ` · lookups so far $${call.cost_usd.toFixed(3)}`}
          </p>
        </div>
        <div className="flex gap-2">
          <button type="button" onClick={() => void open(null)} className="text-sm px-3 py-1.5 rounded-md border border-slate-300 dark:border-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800">
            <X size={14} className="inline -mt-0.5" /> Close
          </button>
          <button type="button" onClick={() => { if (confirm('Delete this call, its items and lookups?')) void remove(call.id); }}
            className="text-sm px-3 py-1.5 rounded-md border border-red-300 text-red-700 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/40">
            <Trash2 size={14} className="inline -mt-0.5" /> Delete
          </button>
        </div>
      </div>

      <CallFacts key={call.id} />

      <section className="space-y-3">
        <h3 className="font-semibold">What the caller gave away</h3>
        {call.items.length === 0 && <p className="text-sm text-slate-500">Nothing yet. Add a number, site or name below.</p>}
        <ul className="space-y-3">{call.items.map((item) => <ItemCard key={item.id} item={item} />)}</ul>
        <AddItem />
      </section>

      <section className="space-y-3">
        <h3 className="font-semibold">Reports to file</h3>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Written from this call by code; nothing is sent. Copy each one into the official form. Lookup findings appear
          when ticked “In reports”. Reverse-phone leads appear only in agency reports (FTC, attorney general, IC3), and
          only if you tick them.
        </p>
        <ul className="space-y-3">{call.reports.map((r) => <ReportCard key={r.key} report={r} />)}</ul>
      </section>
    </div>
  );
}
