// 与后端 schemas 对应的类型定义

export type Role = 'pm' | 'translator' | 'reviewer'
export type TranslationStatus = 'empty' | 'draft' | 'submitted' | 'approved'

export interface LoginUser {
  username: string
  display_name: string
  role: string
  roles: Role[]
}

export interface MessageKeyDto {
  id: number
  key: string
  page_code: string
  page_name: string
  context_tag: string
  description: string
  sample_data: Record<string, unknown>
  source_template: unknown
  current_revision: number
  is_deleted: boolean
  clarification_open_count: number
  clarification_locked: boolean
}

export interface TranslationDto {
  id: number
  key_id: number
  key: string
  page_code: string
  context_tag: string
  language: string
  target_template: unknown | null
  status: TranslationStatus
  source_revision: number
  current_revision: number
  stale: boolean
  suggested: boolean
  last_translator: string | null
  last_reviewer: string | null
  source_template: unknown
  sample_data: Record<string, unknown>
  clarification_blocked: boolean
}

export interface PrefillResult {
  strategy: 'cross_context' | 'context_bound'
  suggested: number
  skipped_already_filled: number
  suggestions: Array<{
    target_key: string
    donor_key: string
    context_tag: string
    target_template: unknown
  }>
}

export interface ReleaseItem {
  key: string
  page_code: string
  context_tag: string
  source_revision: number
  source_template: unknown
  target_template: unknown
  is_fallback: boolean
  reviewer: string | null
}

export interface ReleaseBatch {
  id: number
  batch_no: string
  language: string
  total_keys: number
  translated_count: number
  fallback_count: number
  created_by: string
  created_at: string
  items: ReleaseItem[]
  missing_keys?: Array<{ key: string; reason: string }>
  clarification_blocked?: BlockedPublishItem[]
}

export interface SamplePageItem {
  key: string
  context_tag: string
  is_fallback: boolean
  source_revision: number
  raw_template: unknown
  text: string | null
  error?: string
}

export interface SamplePage {
  page_code: string
  batch_no: string
  language: string
  variables: Record<string, unknown>
  items: SamplePageItem[]
  errors: Array<{ key: string; error: string }>
}

export interface EventRow {
  id: number
  actor: string
  action: string
  target: string
  detail: string
  created_at: string
}

export interface Stats {
  language: string
  total: number
  by_status: Record<TranslationStatus, number>
  stale_count: number
  open_suggestions: number
  clarification_blocked: number
}

// ---------- 译者澄清办理 ----------

export type ClarificationStatus =
  | 'open_context'
  | 'awaiting_pm'
  | 'awaiting_translator'
  | 'resolved'
  | 'obsolete'

export type SourceProtocol = 'lock' | 'parallel'
export type ChangeKind = 'semantic' | 'equivalent'

export interface ClarificationLanguage {
  language: string
  status: 'blocked' | 'accepted'
  raised_by: string
  accepted_answer_id: number | null
  accepted_source_revision: number | null
  accepted_by: string | null
  accepted_day: number | null
  invalidate_note: string
}

export interface ClarificationAnswer {
  id: number
  seq: number
  pm_username: string
  content: string
  source_revision: number
  quoted_source: unknown
  answer_day: number
  superseded: boolean
  supersede_note: string
}

export interface ClarificationEvent {
  id: number
  day: number
  actor: string
  actor_role: string
  event_type: string
  detail: string
  created_at: string
}

export interface ClarificationQuestion {
  id: number
  key_id: number
  key: string
  page_code: string
  page_action: string
  doubt: string
  evidence_text: string
  status: ClarificationStatus
  status_label: string
  owner_username: string
  pm_owner: string
  source_revision: number
  current_revision: number
  source_moved: boolean
  quoted_source: unknown
  current_source: unknown
  lock_active: boolean
  protocol: SourceProtocol
  created_day: number
  closed_day: number | null
  close_note: string
  reopen_count: number
  languages: ClarificationLanguage[]
  answers: ClarificationAnswer[]
  valid_answer_id: number | null
  translations: Record<string, { status: string; source_revision: number; stale: boolean }>
  events: ClarificationEvent[]
}

export interface ClarificationSettings {
  protocol: SourceProtocol
  demo_day: number
  deadline_day: number
  status_labels: Record<string, string>
}

export interface BlockedPublishItem {
  question_id: number
  key: string
  language: string
  question_status: ClarificationStatus
  question_status_label: string
  quoted_source: unknown
  current_revision: number
  question_revision: number
  page_code: string
  page_action: string
  doubt: string
  raised_by: string
  pm_owner: string
  created_day: number
  manuscript_status: string
  has_valid_answer: boolean
}

export interface DeadlineReport {
  today_day: number
  deadline_day: number
  deadline_hit: boolean
  blocked_total: number
  by_question_status: Record<string, number>
  can_claim_complete: boolean
  verdict: string
}
