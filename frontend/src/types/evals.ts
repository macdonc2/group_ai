// Types for the Evals tab. Mirrors agent_system/adapters/inbound/api/routes/evals.py
// and the TurnTrace.to_dict() shape in adapters/outbound/telemetry/trace.py.

export interface TraceSpan {
  node: string;
  seq: number;
  start_ms: number;
  end_ms: number | null;
  duration_ms: number | null;
  input_tokens?: number;
  output_tokens?: number;
  llm_ms?: number;
  cost_usd?: number;
}

export interface TraceDecision {
  t_ms: number;
  seq: number | null;
  node: string;
  predicate: string;
  result: boolean;
  next: string;
  inputs: Record<string, unknown>;
}

export interface TraceEvent {
  t_ms: number;
  seq: number | null;
  type: string;
  node: string;
  message: string;
  data: Record<string, unknown>;
}

export interface RetrievalHit {
  id?: string;
  name?: string;
  type?: string;
  role?: string;
  score?: number | null;
  content?: string;
  used_in_prompt?: boolean;
  rank?: number;        // position as returned, 1 first (traces from before this was recorded have none)
  url?: string;
  truncated?: boolean;  // the text was cut for length before the model saw it
}

export interface TraceRetrieval {
  t_ms: number;
  seq: number | null;
  node: string | null;
  source: string;
  query: string;
  params: Record<string, unknown>;
  total?: number;       // how many came back; `hits` keeps the first 25
  hits: RetrievalHit[];
}

export interface TraceToolCall {
  t_ms: number;
  seq: number | null;
  tool: string;
  arguments: Record<string, unknown>;
  result: string | null;
  success: boolean;
  duration_ms: number;
}

export interface TraceLLMCall {
  node: string | null;
  agent: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  duration_ms: number;
  cost_usd: number | null;
  at_ms: number;
  input_preview: string | null;
  output_preview: string | null;
  role: 'system' | 'judge';
}

export interface Usage {
  llm_calls: number;
  input_tokens: number;
  output_tokens: number;
  cached_tokens: number;
  embedding_tokens: number;
  cost_usd: number | null;
  unpriced_calls: number;
}

export interface TurnTrace {
  version: number;
  user_input: string;
  started_at?: number;
  total_ms: number | null;
  path: string[];
  spans: TraceSpan[];
  decisions: TraceDecision[];
  events: TraceEvent[];
  retrievals: TraceRetrieval[];
  tool_calls: TraceToolCall[];
  llm_calls: TraceLLMCall[];
  embedding_calls: { node: string | null; model: string; tokens: number; duration_ms: number; cost_usd: number | null }[];
  usage: Usage;
  response: string | null;
  error: string | null;
  // how much of the conversation the model was shown on this turn; absent on older traces
  history?: { shown: number; omitted: number; clipped: number } | null;
}

export interface FsmTopology {
  start: string;
  nodes: { id: string; doc: string }[];
  edges: { source: string; target: string; label: string | null }[];
}

export interface EvalSuite {
  name: string;
  kind: 'agent' | 'research';
  description: string;
  claim?: string; // what a pass on the suite supports
  does_not_show?: string; // and what it does not
  rubrics: string[];
  cases: string[];
}

export interface EvalRunItem {
  id: string;
  suite: string;
  status: 'running' | 'complete' | 'failed' | 'interrupted';
  judge: string;
  git_sha: string | null;
  started_at: string | null;
  completed_at: string | null;
  pass_rate: number | null;
  pass_rate_interval?: RateInterval | null;
  cases: number | null;
  passed: number | null;
  cost_usd: number | null;
  p50_ms: number | null;
  total: number | null;
  done: number | null;
  live: boolean;
}

/** 95% interval on a rate; `method` says how it was computed (see evals/stats.py). */
export interface RateInterval { low: number; high: number; level: number; method: string; cases?: number }

/** How repeatable results are across k attempts per case. */
export interface EvalConsistency {
  k: number;
  pass_all_k: number;
  pass_any: number;
  always_fail: string[];
  flaky: string[];
  flaky_rate: number;
}

export interface EvalSummary {
  cases: number;
  passed: number;
  pass_rate: number | null;
  distinct_cases?: number;
  pass_rate_interval?: RateInterval | null;
  consistency?: EvalConsistency | null;
  /** Set for a hard-gate suite (every case must pass); null otherwise. */
  gate?: { rule: string; passed: boolean; failed_cases: string[] } | null;
  deterministic: Record<string, number>;
  judge: Record<string, Record<string, number>>;
  agreement: { judges: string[]; n: number; exact: number | null; within_1: number | null; weighted_kappa: number | null } | null;
  latency: {
    turn_p50_ms: number | null;
    turn_p95_ms: number | null;
    by_node: Record<string, { p50: number | null; p95: number | null; n: number }>;
  };
  cost: {
    system_usd: number | null;
    per_case_usd: number | null;
    judge_usd: number | null;
    unpriced_cases: number;
    unpriced_calls?: number;
    judge_unpriced_calls?: number;
    tokens: { input: number; output: number };
  };
  failure_counts: Record<string, number>;
  flag_counts?: Record<string, number>;
}

export interface EvalRunDetail extends EvalRunItem {
  config: Record<string, unknown>;
  summary: EvalSummary | Record<string, never>;
  failure_analysis_md: string | null;
  error: string | null;
}

export interface EvalCaseRow {
  id: string;
  case_id: string;
  repeat: number;
  passed: boolean;
  failure_tags: string[];
  description: string;
  user: string | null;
  scores: Record<string, { score: number; passed: boolean }>;
  judge_means: Record<string, number | null>;
  total_ms: number | null;
  cost_usd: number | null;
  error: string | null;
}

export interface ScoreDetail {
  name: string;
  score: number;
  passed: boolean;
  tag: string;
  detail: Record<string, unknown>;
}

export interface RubricJudgement {
  dimensions?: Record<string, { score: number | null; rationale: string }>;
  mean?: number | null;
  summary?: string;
  error?: string;
}

export interface EvalTurn {
  user: string;
  response: string;
  trace?: TurnTrace;
  research?: { sources: Record<string, unknown>[]; usage: Record<string, unknown>; status: string; lanes_with_findings: string[] };
}

export interface EvalCaseDetail {
  id: string;
  run_id: string;
  case_id: string;
  repeat: number;
  passed: boolean;
  failure_tags: string[];
  case: {
    id: string;
    description?: string;
    seed?: Record<string, unknown[] | boolean>;
    turns?: string[];
    expect?: { route?: string[] | null; forbid_nodes?: string[]; answer_criteria?: string | null } & Record<string, unknown>;
    question?: string;
  };
  scores: Record<string, ScoreDetail>;
  judgements: Record<string, Record<string, RubricJudgement>>;
  entity_snapshot: Record<string, Record<string, unknown>[]> | null;
  turns: EvalTurn[];
  total_ms: number | null;
  cost_usd: number | null;
  judge_cost_usd: number | null;
  error: string | null;
  labels?: HumanLabels;
}

/** A person's pass/fail per rubric, or "overall" for the whole case. */
export type HumanLabels = Record<string, { passed: boolean; note: string }>;

export interface TracedConversation {
  conversation_id: string;
  title: string | null;
  messages: number;
  traced_turns: number;
  last_at: string;
}

/** One turn of a real conversation; `trace` is null for turns from before tracing. */
export interface ConversationTrace {
  user: string;
  response: string | null;
  trace: TurnTrace | null;
  created_at: string | null;
}

export interface RunComparison {
  a: EvalRunItem;
  b: EvalRunItem;
  metrics: { metric: string; a: number | null; b: number | null; delta: number | null }[];
  regressions: string[];
  fixes: string[];
  paired?: PairedComparison;
  // whether both runs were graded against the same cases, scoring and rubrics (evals/provenance.py)
  provenance?: { comparable: boolean | null; known: boolean; changed_cases: string[]; scoring_changed: boolean | null; changed_rubrics: string[]; note: string };
}

export interface PairedComparison {
  shared_cases: number;
  verdict: 'better' | 'worse' | 'no_clear_difference' | 'no_shared_cases';
  pass_rate_a?: number;
  pass_rate_b?: number;
  difference?: number;
  interval?: RateInterval;
  p_value?: number;
  improved?: string[];
  worsened?: string[];
}

export interface GraderCalibration {
  grader: string;
  rubric: string;
  n: number;
  human_pass: number;
  human_fail: number;
  agreement: number | null;
  catches_failures: number | null;
  passes_good: number | null;
  kappa: number | null;
  status: 'needs_more_labels' | 'trustworthy' | 'unreliable';
  by_threshold?: { threshold: number; agreement: number | null; catches_failures: number | null; passes_good: number | null }[];
  disagreements: { result_id: string; run_id: string | null; case_id: string | null; human: boolean; grader_mean: number | null; note: string }[];
}

export interface CalibrationReport {
  labelled_results: number;
  labels: number;
  min_labels: number;
  min_per_class: number;
  graders: GraderCalibration[];
}

// Trace review (evals/trace_review.py): a person reads their own real conversations and names
// what went wrong. A unit is a whole conversation, or one stand-alone turn (recipe pitch, graph question).

export type CriterionVerdict = 'pass' | 'fail';
export type FailureKind = 'single_turn' | 'anchoring' | 'truncation' | 'instruction_drift' | 'memory_across_sessions' | 'unknown';

/** The drill-down on a failed conversation of more than one turn. */
export interface ReviewDiagnosis {
  cannot_tell: boolean; // the reader could not say which turn went wrong first
  kind: FailureKind | null;
  decided_by: 'reading' | 'replay';
}

export interface TraceReview {
  passed: boolean | null;
  note: string;
  failure_modes: string[];
  first_bad_trace_id?: string | null; // the first turn that went wrong, for a failed conversation
  tags?: string[]; // needed_correction (on a pass), not_the_model (on a fail)
  criteria?: Record<string, CriterionVerdict>; // a verdict per criterion that has a rubric, apart from `passed`
  diagnosis?: ReviewDiagnosis | null;
  updated_at?: string | null;
}

/** What a save sends. `tags`, `criteria` and `diagnosis` left out keep what is stored. */
export interface ReviewSaveBody {
  passed: boolean | null;
  note: string;
  failure_modes: string[];
  first_bad_trace_id: string | null;
  tags?: string[];
  criteria?: Record<string, CriterionVerdict>;
  diagnosis?: ReviewDiagnosis;
}

export interface RubricExample {
  verdict: CriterionVerdict;
  case: string;
  why: string;
}

/** A written rule: a yes/no question, when it passes and fails, and how the hard cases go. */
export interface Rubric {
  question: string;
  pass_when: string[];
  fail_when: string[];
  decision_rules: string[];
  tiebreaker: string;
  examples: RubricExample[];
}

export interface ReviewRubrics {
  version: number;
  tags: { name: string; applies_to: CriterionVerdict; meaning: string }[];
  session: Rubric & { unjudged_when: string; add_ons: Record<string, string> };
  criteria: (Rubric & { name: string; evaluator: 'judge' | 'code' })[];
  failure_kinds: FailureKind[];
}

export interface ReviewQueueItem {
  id: string;
  kind: 'conversation' | 'turn';
  source: string;
  title: string; // how the conversation opened
  turns: number;
  errors: number;
  error: string | null;
  tools: number;
  auto_flags?: number; // search queries carrying a number the model was not given
  flags?: string[]; // what the per-turn code checks stored: turn_error, tool_failed, search_empty, search_ungrounded
  steps?: { tool: string; ok: boolean }[]; // tool calls across the turns, in order
  answer?: string; // the last thing the assistant said, clipped
  cost_usd: number | null;
  last_at: string | null;
  review: TraceReview | null;
}

export interface ReviewQueue {
  total: number;
  window_units: number;
  window_turns: number;
  flagged?: number; // of `total`, how many a code check flagged
  items: ReviewQueueItem[];
}

export interface ReviewTurn {
  trace_id: string | null; // null for a chat turn from before tracing: text only
  user: string;
  response: string;
  trace: TurnTrace | null;
  created_at: string | null;
}

export interface ReviewUnit {
  id: string;
  kind: 'conversation' | 'turn';
  source: string;
  conversation_id: string;
  turns: ReviewTurn[];
  review: TraceReview | null;
  checks?: ReviewCheck[]; // what the code checks saw, by turn
}

export interface ReviewCheck {
  check: string;
  turn: number; // 0-based
  query: string;
  numbers: string[]; // not given to the model: the check fails on these
  names: string[]; // capitalised words not given to the model: suspects only
  failed: boolean;
}

export interface DraftCase {
  yaml: string;
  todo: string[];
  warning: string;
  turns_kept: number;
  turns_total: number;
}

export interface CheckAgreement {
  check: string;
  mode: string;
  units_with_a_search: number;
  labelled: number;
  caught: number;
  missed: number;
  false_alarms: number;
  correctly_clean: number;
  units: { id: string; flagged: boolean; labelled: boolean; passed: boolean }[];
  note: string;
}

export interface ReviewSummary {
  reviewed: number;
  passed: number;
  failed: number;
  undecided: number;
  failed_without_mode: number;
  modes: { mode: string; count: number; share_of_failed: number | null; sources: Record<string, number> }[];
  reviews_since_new_mode: number;
  settled_after: number;
  settled: boolean;
  sources: { source: string; traces: number; reviewed: number }[]; // `traces` counts units
  tags?: Record<string, number>;
  // explicit verdicts per criterion: the labels a judge for it will be tuned and tested on
  criteria?: { criterion: string; checked: number; passed: number; failed: number; failed_on_passing: number }[];
  // verdicts by number of turns; no rate under 5 judged conversations
  by_length?: { turns: string; reviewed: number; passed: number; failed: number; undecided: number; too_few: boolean;
                pass_rate: number | null; low: number | null; high: number | null }[];
  drilldown?: { failed_multi_turn: number; first_bad_marked: number; cannot_tell: number; missing_first_bad: number;
                missing_kind: number; kinds: Record<string, number> };
}

export type ReviewShow = 'unreviewed' | 'reviewed' | 'failed' | 'all';
export type ReviewOrder = 'flagged' | 'random' | 'recent';

// Error analysis after the first read (evals/error_analysis.py): every note as a row, failure
// modes with a definition, and the notes laid out by how alike they read.

export interface ReviewNote extends TraceReview {
  id: string;
  kind: 'conversation' | 'turn';
  source: string;
  title: string; // how the conversation opened
  created_at: string | null;
}

export interface FailureMode {
  mode: string;
  definition: string;
  examples: string[]; // unit ids pinned as reference examples
  defined: boolean; // false: used in reviews, never given a definition
  count: number;
  share_of_reviewed: number | null; // over every trace read
  share_of_failed: number | null;
  sources: Record<string, number>;
}

export interface ReviewNotes {
  notes: ReviewNote[];
  modes: FailureMode[];
  hidden: number; // earlier reviews left out by the round's start date
}

export interface NoteClusters {
  points: { id: string; x: number; y: number; cluster: number }[];
  clusters: { cluster: number; size: number; representatives: string[] }[];
  k: number;
  silhouette: number | null; // near 1: tight, separate groups; near 0: they overlap
  weak: boolean;
  embedded: number; // notes sent to the embedding model by this request
  notes: number;
  needed: number;
}

export type ReviewStep = 'read' | 'table' | 'group' | 'recode';
