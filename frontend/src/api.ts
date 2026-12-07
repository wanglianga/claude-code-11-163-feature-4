import type {
  BlockedPublishItem,
  ClarificationQuestion,
  ClarificationSettings,
  DeadlineReport,
  EventRow,
  LoginUser,
  MessageKeyDto,
  PrefillResult,
  ReleaseBatch,
  SamplePage,
  Stats,
  TranslationDto,
} from './types'

const TOKEN_KEY = 'i18n_username'

export function getUsername(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setUsername(username: string | null) {
  if (username) localStorage.setItem(TOKEN_KEY, username)
  else localStorage.removeItem(TOKEN_KEY)
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const username = getUsername()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string> | undefined),
  }
  if (username) headers['X-Username'] = username
  const resp = await fetch(path, { ...options, headers })
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`
    try {
      const body = await resp.json()
      detail = body.detail || detail
    } catch {
      /* ignore */
    }
    throw new Error(detail)
  }
  if (resp.status === 204) return undefined as T
  return resp.json() as Promise<T>
}

export const api = {
  login: (username: string, password: string) =>
    request<LoginUser>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  logout: () => request<{ status: string }>('/api/auth/logout', { method: 'POST' }),
  meta: () => request<{
    languages: Array<{ code: string; name: string }>
    prefill_strategies: Array<{ code: string; name: string }>
    statuses: Record<string, string>
  }>('/api/meta'),

  listKeys: (pageCode?: string, includeDeleted = false) =>
    request<MessageKeyDto[]>(
      `/api/keys?include_deleted=${includeDeleted}${pageCode ? `&page_code=${pageCode}` : ''}`,
    ),
  createKey: (payload: unknown) =>
    request<MessageKeyDto>('/api/keys', { method: 'POST', body: JSON.stringify(payload) }),
  updateKey: (id: number, payload: unknown) =>
    request<MessageKeyDto>(`/api/keys/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  deleteKey: (id: number) =>
    request<{ is_deleted: boolean }>(`/api/keys/${id}`, { method: 'DELETE' }),
  keyHistory: (id: number) =>
    request<{
      key: string
      revisions: Array<{
        revision: number
        source_template: unknown
        context_tag: string
        change_note: string
        created_at: string
      }>
      review_records: Array<{
        action: string
        language: string
        source_revision: number
        target_template: unknown
        reviewer: string
        comment: string
        created_at: string
      }>
    }>(`/api/keys/${id}/history`),

  validateTemplate: (template: unknown) =>
    request<{ valid: boolean; type?: string; placeholders?: unknown; detail?: string }>(
      '/api/templates/validate',
      { method: 'POST', body: JSON.stringify({ template, variables: {} }) },
    ),
  renderTemplate: (template: unknown, variables: Record<string, unknown>) =>
    request<{ text: string; html_escaped: string }>('/api/templates/render', {
      method: 'POST',
      body: JSON.stringify({ template, variables }),
    }),

  translations: (language: string, status?: string, pageCode?: string) => {
    const q = new URLSearchParams({ language })
    if (status) q.set('status', status)
    if (pageCode) q.set('page_code', pageCode)
    return request<TranslationDto[]>(`/api/translations?${q.toString()}`)
  },
  stats: (language: string) => request<Stats>(`/api/stats?language=${language}`),
  saveDraft: (id: number, target_template: unknown) =>
    request<TranslationDto>(`/api/translations/${id}/draft`, {
      method: 'PUT',
      body: JSON.stringify({ target_template }),
    }),
  submit: (id: number) =>
    request<TranslationDto>(`/api/translations/${id}/submit`, { method: 'POST' }),
  review: (id: number, approve: boolean, comment: string) =>
    request<TranslationDto>(
      `/api/translations/${id}/review?approve=${approve}`,
      { method: 'POST', body: JSON.stringify({ comment }) },
    ),
  prefill: (language: string, strategy: string) =>
    request<PrefillResult>('/api/prefill', {
      method: 'POST',
      body: JSON.stringify({ language, strategy }),
    }),
  suggestions: (language: string) =>
    request<
      Array<{
        target_key: string
        donor_key: string
        language: string
        strategy: string
        target_template: unknown
        applied: boolean
        created_at: string
      }>
    >(`/api/suggestions?language=${language}`),

  createRelease: (language: string) =>
    request<ReleaseBatch>('/api/releases', {
      method: 'POST',
      body: JSON.stringify({ language }),
    }),
  listReleases: () => request<ReleaseBatch[]>('/api/releases'),
  getRelease: (id: number) => request<ReleaseBatch>(`/api/releases/${id}`),
  releasePackage: (id: number) =>
    request<{
      batch_no: string
      language: string
      messages: Record<string, unknown>
      fallback_keys: string[]
    }>(`/api/releases/${id}/package`),

  samplePage: (pageCode: string, batchId: number, variables: Record<string, unknown>) =>
    request<SamplePage>(
      `/api/sample-pages/${pageCode}?batch_id=${batchId}&variables=${encodeURIComponent(
        JSON.stringify(variables),
      )}`,
    ),

  events: (limit = 100) => request<EventRow[]>(`/api/events?limit=${limit}`),

  // ---------- 译者澄清办理 ----------
  clarificationSettings: () => request<ClarificationSettings>('/api/clarifications/settings'),
  setProtocol: (protocol: 'lock' | 'parallel') =>
    request<{ protocol: string }>('/api/clarifications/protocol', {
      method: 'PUT',
      body: JSON.stringify({ protocol }),
    }),
  setDemoDay: (day: number) =>
    request<{ demo_day: number }>('/api/clarifications/demo-day', {
      method: 'PUT',
      body: JSON.stringify({ day }),
    }),
  deadlineReport: () =>
    request<DeadlineReport>('/api/clarifications/deadline-report'),
  blockedClarifications: (language?: string) =>
    request<BlockedPublishItem[]>(
      `/api/clarifications/blocked${language ? `?language=${language}` : ''}`,
    ),
  listClarifications: (params?: { status?: string; key_id?: number; language?: string }) => {
    const q = new URLSearchParams()
    if (params?.status) q.set('status', params.status)
    if (params?.key_id) q.set('key_id', String(params.key_id))
    if (params?.language) q.set('language', params.language)
    const qs = q.toString()
    return request<ClarificationQuestion[]>(`/api/clarifications${qs ? `?${qs}` : ''}`)
  },
  getClarification: (id: number) =>
    request<ClarificationQuestion>(`/api/clarifications/${id}`),
  createClarification: (payload: unknown) =>
    request<ClarificationQuestion>('/api/clarifications', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  addEvidence: (id: number, text: string, ready: boolean) =>
    request<ClarificationQuestion>(`/api/clarifications/${id}/evidence`, {
      method: 'POST',
      body: JSON.stringify({ text, ready }),
    }),
  answerClarification: (id: number, content: string, basis_revision?: number) =>
    request<ClarificationQuestion>(`/api/clarifications/${id}/answers`, {
      method: 'POST',
      body: JSON.stringify({ content, basis_revision }),
    }),
  transferClarification: (id: number, new_pm_username: string) =>
    request<ClarificationQuestion>(`/api/clarifications/${id}/transfer`, {
      method: 'POST',
      body: JSON.stringify({ new_pm_username }),
    }),
  acceptClarification: (id: number, language: string) =>
    request<ClarificationQuestion>(`/api/clarifications/${id}/accept`, {
      method: 'POST',
      body: JSON.stringify({ language }),
    }),
  withdrawClarification: (id: number, note: string) =>
    request<ClarificationQuestion>(`/api/clarifications/${id}/withdraw`, {
      method: 'POST',
      body: JSON.stringify({ note }),
    }),
  invalidateClarification: (id: number, note: string) =>
    request<ClarificationQuestion>(`/api/clarifications/${id}/invalidate`, {
      method: 'POST',
      body: JSON.stringify({ note }),
    }),
}
