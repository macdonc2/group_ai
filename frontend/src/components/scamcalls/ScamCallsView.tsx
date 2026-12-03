import { useEffect } from 'react';
import { AlertCircle, X } from 'lucide-react';
import { useScamStore } from '../../stores/scamStore';
import { NewCallForm } from './NewCallForm';
import { CallSheet } from './CallSheet';
import { SharedList } from './SharedList';

/** The Scam Calls tab: log a call, look up what the caller gave away, and copy out the reports. */
export function ScamCallsView() {
  const init = useScamStore((s) => s.init);
  const openId = useScamStore((s) => s.openId);
  const call = useScamStore((s) => s.call);
  const error = useScamStore((s) => s.error);
  const dismiss = useScamStore((s) => s.dismiss);
  const status = useScamStore((s) => s.status);
  const showList = useScamStore((s) => s.showList);

  useEffect(() => { void init(); }, [init]);

  return (
    <div className="flex-1 min-h-0 overflow-y-auto">
      <div className="max-w-4xl mx-auto px-4 sm:px-6 py-6 space-y-5">
        {!openId && !showList && (
          <header className="space-y-1">
            <h1 className="text-2xl font-semibold">Log a scam call</h1>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Record the call, look up the numbers, sites and companies they gave you, and get reports ready for the
              FTC, FCC, your carrier and your attorney general.
              {status && !status.carrier_lookup && ' Carrier lookups are off (no Twilio account set up).'}
            </p>
          </header>
        )}
        {error && (
          <div role="alert" className="flex items-start gap-2 rounded-md border border-red-300 bg-red-50 dark:bg-red-950/40 text-red-800 dark:text-red-300 px-3 py-2 text-sm">
            <AlertCircle className="w-4 h-4 mt-0.5 shrink-0" />
            <span className="flex-1">{error}</span>
            <button type="button" onClick={dismiss} aria-label="Dismiss"><X className="w-4 h-4" /></button>
          </div>
        )}
        {showList ? <SharedList /> : openId && call ? <CallSheet /> : <NewCallForm />}
      </div>
    </div>
  );
}
