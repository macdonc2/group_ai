import { useState } from 'react';
import { AlertCircle, Brain, Flag, Info, Loader2, SkipForward, Sparkles, Wrench, X } from 'lucide-react';
import { cn } from '../../lib/utils';
import type { LoopStep, TurnSummary } from '../../types';

// The loop engine's turn, step by step: each model call, each tool call, what code added to
// the reply, how the loop ended and the memory step after it. Everything here is rendered as
// text: arguments and result summaries can contain private data and untrusted web content.

function fmtMs(ms: number | null | undefined): string {
  if (ms == null) return '';
  return ms >= 1000 ? `${(ms / 1000).toFixed(ms >= 10000 ? 0 : 1)}s` : `${Math.round(ms)}ms`;
}

function fmtTokens(n: number | null | undefined): string {
  if (!n) return '0';
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

function fmtUsd(v: number): string {
  if (v === 0) return '$0';
  return v < 0.01 ? `$${v.toFixed(4)}` : `$${v.toFixed(3)}`;
}

function argText(value: unknown): string {
  return typeof value === 'string' ? value : JSON.stringify(value);
}

const STOPPED_LABEL: Record<string, string> = {
  answered: 'Answered',
  step_limit: 'Stopped: step limit reached',
  timeout: 'Stopped: took too long',
  error: 'Ended with an error',
};

function stepTitle(step: LoopStep): string {
  switch (step.kind) {
    case 'model': return `Model step ${step.n ?? ''}`.trim();
    case 'tool': return step.tool ?? 'tool';
    case 'note': return 'Added by code';
    case 'end': return STOPPED_LABEL[step.stopped ?? ''] ?? 'Loop ended';
    case 'memory': return 'Memory update';
  }
}

function stepLine(step: LoopStep): string | null {
  if (step.status === 'skipped') return 'Not run: the step limit was reached first';
  if (step.status === 'interrupted') return 'Stopped before it finished';
  switch (step.kind) {
    case 'model':
      if (step.status === 'running') return 'Deciding what to do…';
      if (step.decision === 'tools') return `Asked for ${(step.tools ?? []).join(', ') || 'a tool'}`;
      if (step.decision === 'reply') return 'Wrote the reply';
      return null;
    case 'tool':
      return step.status === 'running' ? 'Running…' : null;
    case 'note':
      return step.text ?? null;
    case 'end': {
      const calls = step.requests != null ? `${step.requests} model ${step.requests === 1 ? 'call' : 'calls'}` : null;
      const tools = step.tool_calls != null ? `${step.tool_calls} tool ${step.tool_calls === 1 ? 'call' : 'calls'}` : null;
      return [calls, tools].filter(Boolean).join(' · ') || null;
    }
    case 'memory':
      return step.status === 'running' ? 'Saving what this turn taught…' : 'Saved what this turn taught';
  }
}

function StepIcon({ step }: { step: LoopStep }) {
  const cls = 'w-3.5 h-3.5';
  if (step.status === 'running') return <Loader2 className={cn(cls, 'animate-spin')} />;
  if (step.status === 'failed') return step.kind === 'end' ? <AlertCircle className={cls} /> : <X className={cls} />;
  if (step.status === 'skipped') return <SkipForward className={cls} />;
  if (step.status === 'interrupted') return <AlertCircle className={cls} />;
  switch (step.kind) {
    case 'model': return <Sparkles className={cls} />;
    case 'tool': return <Wrench className={cls} />;
    case 'note': return <Info className={cls} />;
    case 'end': return <Flag className={cls} />;
    case 'memory': return <Brain className={cls} />;
  }
}

const STATUS_RING: Record<LoopStep['status'], string> = {
  running: 'border-blue-500 text-blue-500 animate-pulse-subtle',
  ok: 'border-green-500 text-green-600 dark:text-green-400',
  failed: 'border-red-500 text-red-500',
  interrupted: 'border-amber-500 text-amber-500',
  skipped: 'border-slate-300 dark:border-slate-600 border-dashed text-slate-400',
};

function ToolBody({ step }: { step: LoopStep }) {
  const [open, setOpen] = useState(false);
  const args = Object.entries(step.args ?? {});
  const summary = step.summary ?? '';
  const long = summary.length > 140 || summary.split('\n').length > 3;
  return (
    <div className="mt-1 space-y-1">
      {args.length > 0 && (
        <dl className="text-xs font-mono text-slate-600 dark:text-slate-300">
          {args.map(([key, value]) => (
            <div key={key} className="flex gap-1.5 min-w-0">
              <dt className="shrink-0 text-slate-400 dark:text-slate-500">{key}</dt>
              <dd className="min-w-0 break-words">{argText(value)}</dd>
            </div>
          ))}
        </dl>
      )}
      {summary && (
        <div className={cn(
          'rounded px-2 py-1.5 text-xs',
          step.status === 'failed'
            ? 'bg-red-50 dark:bg-red-950/40 text-red-800 dark:text-red-200'
            : 'bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300',
        )}>
          <p className={cn('whitespace-pre-wrap break-words', !open && 'line-clamp-3')}>{summary}</p>
          {(long || (step.result_chars ?? 0) > summary.length) && (
            <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-slate-400">
              {long ? (
                <button type="button" className="underline" aria-expanded={open} onClick={() => setOpen(!open)}>
                  {open ? 'Show less' : 'Show more'}
                </button>
              ) : <span />}
              {(step.result_chars ?? 0) > summary.length && (
                <span>first {summary.length.toLocaleString()} of {(step.result_chars ?? 0).toLocaleString()} characters</span>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function StepRow({ step, isLast }: { step: LoopStep; isLast: boolean }) {
  const line = stepLine(step);
  const details = Array.isArray(step.detail) ? step.detail.map(argText) : [];
  const usage = step.kind === 'model' && step.input_tokens != null
    ? [`${fmtTokens(step.input_tokens)} in`, `${fmtTokens(step.output_tokens)} out`,
       step.cost_usd != null ? fmtUsd(step.cost_usd) : null].filter(Boolean).join(' · ')
    : null;
  return (
    <li className="relative flex items-start gap-3" data-step-kind={step.kind} data-step-status={step.status}>
      {!isLast && <div className="absolute left-[11px] top-6 w-0.5 h-full -translate-x-1/2 bg-slate-200 dark:bg-slate-700" />}
      <div className={cn(
        'relative z-10 shrink-0 w-6 h-6 rounded-full flex items-center justify-center bg-white dark:bg-slate-800 border-2',
        STATUS_RING[step.status],
      )}>
        <StepIcon step={step} />
      </div>
      <div className="flex-1 pb-4 min-w-0">
        <div className="flex items-baseline justify-between gap-2">
          <p className={cn(
            'text-sm font-medium truncate',
            step.kind === 'tool' && 'font-mono text-[13px]',
            step.status === 'failed' ? 'text-red-600 dark:text-red-400'
              : step.status === 'skipped' ? 'text-slate-400 dark:text-slate-500'
              : 'text-slate-900 dark:text-slate-100',
          )}>
            {stepTitle(step)}
            {step.kind === 'tool' && step.status === 'failed' && <span className="font-sans font-normal"> failed</span>}
          </p>
          {step.duration_ms != null && step.status !== 'skipped' && (
            <span className="text-xs text-slate-400 dark:text-slate-500 shrink-0">{fmtMs(step.duration_ms)}</span>
          )}
        </div>
        {line && <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 break-words">{line}</p>}
        {usage && <p className="text-[11px] text-slate-400 dark:text-slate-500 mt-0.5">{usage}</p>}
        {step.kind === 'tool' && <ToolBody step={step} />}
        {details.map((d) => (
          <p key={d} className="text-[11px] font-mono text-slate-500 dark:text-slate-400 mt-0.5 break-all">{d}</p>
        ))}
      </div>
    </li>
  );
}

export function LoopTraceSummary({ steps, summary, isStreaming }: {
  steps: LoopStep[]; summary: TurnSummary | null; isStreaming: boolean;
}) {
  const models = steps.filter((s) => s.kind === 'model' && s.status !== 'skipped').length;
  const tools = steps.filter((s) => s.kind === 'tool').length;
  const end = steps.find((s) => s.kind === 'end');
  const failed = end?.status === 'failed';
  const totals = [
    summary?.total_ms != null ? fmtMs(summary.total_ms) : end?.duration_ms != null ? fmtMs(end.duration_ms) : null,
    summary?.cost_usd != null ? fmtUsd(summary.cost_usd) : null,
  ].filter(Boolean).join(' · ');
  return (
    <div className="px-4 py-3 border-b border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/50">
      <div className="flex items-center justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
        <span>
          {models} model {models === 1 ? 'step' : 'steps'} · {tools} tool {tools === 1 ? 'call' : 'calls'}
        </span>
        <span title={summary ? `Whole turn: ${fmtTokens(summary.input_tokens)} tokens in, ${fmtTokens(summary.output_tokens)} out, ${summary.llm_calls} model calls including the memory step` : undefined}>
          {isStreaming ? 'running…' : totals}
        </span>
      </div>
      <div className="mt-2 h-1.5 bg-slate-200 dark:bg-slate-700 rounded-full overflow-hidden">
        <div className={cn(
          'h-full w-full',
          isStreaming ? 'bg-blue-500 animate-pulse' : failed ? 'bg-red-500' : 'bg-green-500',
        )} />
      </div>
    </div>
  );
}

export function LoopTrace({ steps }: { steps: LoopStep[] }) {
  return (
    <ol className="space-y-0" aria-label="Steps of this turn, in order">
      {steps.map((step, i) => (
        <StepRow key={step.id} step={step} isLast={i === steps.length - 1} />
      ))}
    </ol>
  );
}
