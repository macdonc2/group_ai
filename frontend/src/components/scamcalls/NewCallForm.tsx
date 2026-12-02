import { useState } from 'react';
import { FileAudio, Loader2, NotebookPen, PhoneIncoming } from 'lucide-react';
import { useScamStore } from '../../stores/scamStore';
import type { CallType, ItemKind } from '../../types/scamcalls';

type Way = 'form' | 'paste' | 'voicemail';

const WAYS: { value: Way; label: string; icon: typeof PhoneIncoming }[] = [
  { value: 'form', label: 'Fill in a form', icon: PhoneIncoming },
  { value: 'paste', label: 'Paste notes or a transcript', icon: NotebookPen },
  { value: 'voicemail', label: 'Upload a voicemail', icon: FileAudio },
];

const EXTRA_KINDS: { value: ItemKind; label: string }[] = [
  { value: 'company', label: 'Company or agency they named' },
  { value: 'person', label: 'Name they gave' },
  { value: 'website', label: 'Website' },
  { value: 'email', label: 'Email address' },
  { value: 'payment', label: 'Payment method they asked for' },
];

const field = 'w-full rounded-md border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-800 px-3 py-2 text-sm';
const label = 'block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1';

/** Log a new scam call: by form, by pasting text, or by uploading the voicemail. */
export function NewCallForm() {
  const create = useScamStore((s) => s.create);
  const createFromVoicemail = useScamStore((s) => s.createFromVoicemail);
  const busy = useScamStore((s) => s.busy);
  const status = useScamStore((s) => s.status);
  const [way, setWay] = useState<Way>('form');

  const [callerId, setCallerId] = useState('');
  const [calledAt, setCalledAt] = useState('');
  const [callback, setCallback] = useState('');
  const [claimed, setClaimed] = useState('');
  const [askedFor, setAskedFor] = useState('');
  const [callType, setCallType] = useState<CallType>('unknown');
  const [moneyLost, setMoneyLost] = useState('');
  const [text, setText] = useState('');
  const [extras, setExtras] = useState<{ kind: ItemKind; value: string }[]>([]);
  const [audio, setAudio] = useState<File | null>(null);

  const saving = busy === 'save';

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (way === 'voicemail') {
      if (audio) await createFromVoicemail(audio, callerId || undefined, calledAt || undefined);
      return;
    }
    await create({
      entered_by: way,
      caller_id: callerId || null,
      called_at: calledAt || null,
      callback_numbers: callback.split(/[,;\n]/).map((n) => n.trim()).filter(Boolean),
      claimed_to_be: claimed || null,
      asked_for: askedFor || null,
      call_type: callType,
      money_lost: moneyLost || null,
      text,
      items: extras.filter((x) => x.value.trim()),
      extract: Boolean(text.trim()),
    });
  };

  return (
    <form onSubmit={submit} className="space-y-5">
      <div className="flex flex-wrap gap-2" role="group" aria-label="How to enter the call">
        {WAYS.map(({ value, label: text, icon: Icon }) => (
          <button
            key={value}
            type="button"
            aria-pressed={way === value}
            onClick={() => setWay(value)}
            className={`inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-sm border ${
              way === value
                ? 'bg-blue-600 border-blue-600 text-white'
                : 'border-slate-300 dark:border-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800'
            }`}
          >
            <Icon size={15} /> {text}
          </button>
        ))}
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label className={label} htmlFor="sc-caller">Caller ID shown on your phone</label>
          <input id="sc-caller" className={field} value={callerId} onChange={(e) => setCallerId(e.target.value)}
            placeholder="(713) 555-0142" inputMode="tel" />
          <p className="text-[11px] text-slate-500 mt-1">Often faked by scammers. It is reported, but never people-searched.</p>
        </div>
        <div>
          <label className={label} htmlFor="sc-when">When they called</label>
          <input id="sc-when" type="datetime-local" className={field} value={calledAt}
            onChange={(e) => setCalledAt(e.target.value)} />
        </div>
      </div>

      {way === 'voicemail' ? (
        <div>
          <label className={label} htmlFor="sc-audio">Voicemail recording (mp3, m4a, wav, webm, ogg; up to 25 MB)</label>
          <input id="sc-audio" type="file" accept="audio/*" className="text-sm"
            onChange={(e) => setAudio(e.target.files?.[0] ?? null)} />
          <p className="text-[11px] text-slate-500 mt-1">
            The recording is sent to OpenAI to be transcribed, then discarded. Only the transcript is kept.
            {status && !status.transcription && ' No OpenAI key is set up, so this will not work yet.'}
          </p>
        </div>
      ) : (
        <>
          {way === 'form' && (
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label className={label} htmlFor="sc-callback">Number they asked you to call back</label>
                <input id="sc-callback" className={field} value={callback} onChange={(e) => setCallback(e.target.value)}
                  placeholder="(888) 555-0199" inputMode="tel" />
              </div>
              <div>
                <label className={label} htmlFor="sc-claimed">Who they claimed to be</label>
                <input id="sc-claimed" className={field} value={claimed} onChange={(e) => setClaimed(e.target.value)}
                  placeholder="Social Security Administration" />
              </div>
              <div>
                <label className={label} htmlFor="sc-asked">What they asked for</label>
                <input id="sc-asked" className={field} value={askedFor} onChange={(e) => setAskedFor(e.target.value)}
                  placeholder="Pay a 'fine' in gift cards" />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className={label} htmlFor="sc-type">Live or recorded</label>
                  <select id="sc-type" className={field} value={callType} onChange={(e) => setCallType(e.target.value as CallType)}>
                    <option value="unknown">Not sure</option>
                    <option value="live">Live person</option>
                    <option value="recorded">Recording</option>
                  </select>
                </div>
                <div>
                  <label className={label} htmlFor="sc-lost">Money lost</label>
                  <input id="sc-lost" className={field} value={moneyLost} onChange={(e) => setMoneyLost(e.target.value)}
                    placeholder="none" />
                </div>
              </div>
            </div>
          )}

          {way === 'form' && (
            <div className="space-y-2">
              <p className={label}>Anything else they gave you</p>
              {extras.map((x, i) => (
                <div key={i} className="flex gap-2">
                  <select className={`${field} w-56`} value={x.kind}
                    onChange={(e) => setExtras(extras.map((y, j) => (j === i ? { ...y, kind: e.target.value as ItemKind } : y)))}>
                    {EXTRA_KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
                  </select>
                  <input className={field} value={x.value} aria-label="Value"
                    onChange={(e) => setExtras(extras.map((y, j) => (j === i ? { ...y, value: e.target.value } : y)))} />
                  <button type="button" className="text-xs text-slate-500 hover:text-red-600 px-2"
                    onClick={() => setExtras(extras.filter((_, j) => j !== i))}>Remove</button>
                </div>
              ))}
              <button type="button" className="text-sm text-blue-600 dark:text-blue-400 hover:underline"
                onClick={() => setExtras([...extras, { kind: 'company', value: '' }])}>+ Add an item</button>
            </div>
          )}

          <div>
            <label className={label} htmlFor="sc-text">
              {way === 'paste' ? 'Your notes, or the voicemail transcript' : 'Notes (optional)'}
            </label>
            <textarea id="sc-text" className={`${field} min-h-40`} value={text} onChange={(e) => setText(e.target.value)}
              placeholder="What did they say? Paste the voicemail text, any numbers, sites or names they gave…" />
            <p className="text-[11px] text-slate-500 mt-1">
              Numbers, websites and emails in the text are found by pattern. A model reads it for companies, names and
              payment methods; each one it finds is kept only if its exact quote is in your text.
            </p>
          </div>
        </>
      )}

      <button type="submit" disabled={saving || (way === 'voicemail' && !audio)}
        className="inline-flex items-center gap-2 rounded-md bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white px-4 py-2 text-sm font-medium">
        {saving && <Loader2 size={15} className="animate-spin" />}
        {saving ? (way === 'voicemail' ? 'Transcribing and reading…' : 'Saving and reading…') : 'Save the call'}
      </button>
    </form>
  );
}
