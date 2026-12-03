export type ItemKind = 'phone' | 'company' | 'person' | 'website' | 'email' | 'payment';
export type ItemRole = 'caller_id' | 'callback' | 'mentioned';
export type ItemOrigin = 'form' | 'pattern' | 'model';
export type CallType = 'live' | 'recorded' | 'unknown';

export interface ScamLink {
  title: string;
  url: string;
}

export interface ScamLookup {
  id: string;
  provider: string;
  people: boolean;
  status: 'ok' | 'nothing' | 'error' | 'not_configured';
  lines: string[];
  links: ScamLink[];
  cost_usd: number;
  in_report: boolean;
  created_at: string;
}

export interface ScamItem {
  id: string;
  kind: ItemKind;
  role: ItemRole;
  value: string;
  display: string;
  origin: ItemOrigin;
  quote: string | null;
  lookups: ScamLookup[];
  can_look_up: boolean;
  people_search_blocked: string | null;
  share_blocked: string | null;
  shared_by_me: boolean;
  on_list: { accounts: number; status: SharedStatus } | null;
}

export interface ScamReport {
  key: string;
  title: string;
  where: string;
  how: string;
  body: string;
}

export interface ScamCallSummary {
  id: string;
  entered_by: 'form' | 'paste' | 'voicemail';
  called_at: string | null;
  caller_id: string | null;
  claimed_to_be: string | null;
  item_count: number;
  created_at: string;
}

export interface ScamSuggestions {
  claimed_to_be?: string | null;
  asked_for?: string | null;
  call_type?: CallType;
  dropped?: { kind: string; value: string; why: string }[];
  model?: string;
  note?: string;
}

export interface ScamCallDetail extends ScamCallSummary {
  asked_for: string | null;
  call_type: CallType;
  money_lost: string | null;
  text: string;
  suggestions: ScamSuggestions;
  items: ScamItem[];
  reports: ScamReport[];
  cost_usd: number;
}

export interface ScamStatus {
  carrier_lookup: boolean;
  company_registry: boolean;
  people_search: boolean;
  people_searches_per_day: number;
  people_searches_today: number;
  transcription: boolean;
}

export interface NewScamCall {
  entered_by: 'form' | 'paste';
  called_at?: string | null;
  caller_id?: string | null;
  callback_numbers?: string[];
  claimed_to_be?: string | null;
  asked_for?: string | null;
  call_type?: CallType;
  money_lost?: string | null;
  text?: string;
  items?: { kind: ItemKind; value: string; role?: ItemRole }[];
  extract?: boolean;
}

export interface ScamCallPatch {
  called_at?: string | null;
  claimed_to_be?: string | null;
  asked_for?: string | null;
  call_type?: CallType;
  money_lost?: string | null;
}

export type SharedStatus = 'pending' | 'approved' | 'hidden';

export interface SharedEntry {
  id: string;
  kind: ItemKind;
  value: string;
  display: string;
  accounts: number;
  first_shared: string | null;
  last_shared: string | null;
  status: SharedStatus;
  shared_by_me: boolean;
}

export interface PublicEntry {
  kind: ItemKind;
  display: string;
  accounts: number;
  first_shared: string | null;
  last_shared: string | null;
}
