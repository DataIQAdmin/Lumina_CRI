// One place that talks to the backend. Every page calls the functions at the bottom, never fetch() directly.

import type {
  MappingChoice,
  MatchSettingsInfo,
  MatchSettingsValues,
  PeoplePage,
  PersonDetail,
  MatchPairRow,
  MatchJob,
  MatchSummary,
  RuleExamples,
  SourceMapping,
  AccountsMapping,
  AuditEvent,
  Briefing,
  ConnectorMapping,
  ConnectorType,
  Interaction,
  NewInteraction,
  OrgUser,
  PageAccess,
  Page,
  RoleCode,
  Source,
  SyncResult,
  SyncRun,
  CustomerBreakdown,
  UploadResult,
  UploadedFile,
  FileRemoval,
  TableRemoval,
  ProfilingSummary,
  ProfiledRecords,
  CountProof,
  HomeSummary,
  Pipeline,
  RawSources,
  RawTable,
  RawTableProfile,
  RegexCheck,
  AssistantAnswer,
  AssistantChart,
  AssistantContext,
  AssistantStreamEvent,
  RegexGeneration,
  RegexLibrary,
  RuleColumns,
  RegexSuggestion,
  RulePreview,
  SavedRegex,
  SilverRows,
  SilverTable,
  User,
  PersonCorrection,
  ReviewQueue,
  QualitySummary,
  SourceSetup,
  GovernanceRow,
  GovernanceSummary,
} from './types'
import { ORG_BASE } from '../organization'

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// The hosted demo's free server sleeps after 15 minutes without visitors. While it starts again (up to three
// minutes) every request gets 502, 503 or 504, or no answer at all. Wait and retry instead of failing, and tell
// the screen so it can say what is happening. While it restarts, the host also answers 429 with its own page
// (not JSON); Lumina's own 429 (too many sign-in attempts) is JSON and is not retried.
const WAKING_STATUSES = [502, 503, 504]

function isWaking(response: Response) {
  if (WAKING_STATUSES.includes(response.status)) return true
  return response.status === 429 && !(response.headers.get('content-type') ?? '').includes('application/json')
}
const WAKING_LIMIT_MS = 180_000
const WAKING_RETRY_MS = 5_000

let waking = false
const wakingListeners = new Set<() => void>()

function setWaking(value: boolean) {
  if (value === waking) return
  waking = value
  wakingListeners.forEach((listener) => listener())
}

export const serverWaking = {
  get: () => waking,
  subscribe: (listener: () => void) => {
    wakingListeners.add(listener)
    return () => {
      wakingListeners.delete(listener)
    }
  },
}

export async function fetchWhileWaking(url: string, init: RequestInit): Promise<Response> {
  const started = Date.now()
  for (;;) {
    let response: Response | null = null
    try {
      response = await fetch(url, init)
    } catch {
      response = null // no answer at all
    }
    if (response && !isWaking(response)) {
      setWaking(false)
      return response
    }
    if (Date.now() - started > WAKING_LIMIT_MS) {
      setWaking(false)
      if (response) return response
      throw new ApiError(0, 'The server did not answer. Please try again in a minute.')
    }
    setWaking(true)
    await new Promise((resolve) => setTimeout(resolve, WAKING_RETRY_MS))
  }
}

// Django rejects POST/PATCH without the CSRF token it put in the csrftoken cookie.
function csrfToken(): string {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/)
  return match ? decodeURIComponent(match[1]) : ''
}

export const SIGNED_OUT_EVENT = 'lumina:signed-out'

// How many data reads are waiting for the server. The app shows a progress bar and dims the page while any wait,
// so a filter, search or next page never looks frozen. Saves are left out: their buttons say what they are doing.
let reading = 0
const readingListeners = new Set<(count: number) => void>()

export const readingState = {
  count: () => reading,
  subscribe(listener: (count: number) => void) {
    readingListeners.add(listener)
    return () => {
      readingListeners.delete(listener)
    }
  },
}

function setReading(change: number) {
  reading = Math.max(0, reading + change)
  readingListeners.forEach((listener) => listener(reading))
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (method !== 'GET') return send<T>(method, path, body)
  setReading(1)
  try {
    return await send<T>(method, path, body)
  } finally {
    setReading(-1)
  }
}

async function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetchWhileWaking(`${ORG_BASE}/api${path}`, {
    method,
    credentials: 'same-origin',
    headers: {
      Accept: 'application/json',
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(method !== 'GET' ? { 'X-CSRFToken': csrfToken() } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    // The session ended (30 minutes without activity, or signed out elsewhere): tell the app to show sign-in.
    if (response.status === 403 && data.detail === 'Authentication credentials were not provided.') {
      window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
    }
    throw new ApiError(response.status, data.detail ?? `Request failed (${response.status})`)
  }
  return data as T
}

const get = <T>(path: string) => request<T>('GET', path)
const post = <T>(path: string, body?: unknown) => request<T>('POST', path, body ?? {})
const patch = <T>(path: string, body: unknown) => request<T>('PATCH', path, body)
const put = <T>(path: string, body: unknown) => request<T>('PUT', path, body)

function query(params: Record<string, string | undefined>): string {
  const clean = Object.entries(params).filter(([, v]) => v) as [string, string][]
  return clean.length ? `?${new URLSearchParams(clean)}` : ''
}

function withFilters(base: string, filters: string): string {
  if (!filters) return base
  return base ? `${base}&${filters}` : `?${filters}`
}

export const api = {
  // Login
  csrf: () => get<{ detail: string }>('/auth/csrf/'),
  login: (username: string, password: string) => post<User>('/auth/login/', { username, password }),
  logout: () => post<void>('/auth/logout/'),
  me: () => get<User>('/auth/me/'),
  changePassword: (current_password: string, new_password: string) =>
    post<void>('/auth/change-password/', { current_password, new_password }),

  // Organization administration (organization admins only)
  users: () => get<OrgUser[]>('/users/'),
  createUser: (body: { username: string; first_name: string; last_name: string; role: RoleCode }) =>
    post<OrgUser>('/users/', body),
  user: (id: number) => get<OrgUser>(`/users/${id}/`),
  updateUser: (id: number, body: Partial<Pick<OrgUser, 'role' | 'is_active' | 'first_name' | 'last_name' | 'extra_pages'>>) =>
    patch<OrgUser>(`/users/${id}/`, body),
  pageAccess: () => get<PageAccess>('/studio/page-access/'),
  savePageAccess: (role: RoleCode, pages: string[] | null) => put<PageAccess>('/studio/page-access/', { role, pages }),
  resetPassword: (id: number) => post<OrgUser>(`/users/${id}/reset-password/`),
  saveLogo: (logo: string) => put<{ logo: string }>('/settings/logo/', { logo }),

  // Connectors
  sources: () => get<Page<Source>>('/sources/'),
  updateSource: (code: string, changes: Partial<Pick<Source, 'enabled' | 'trust' | 'sync_every_hours'>>) =>
    patch<Source>(`/sources/${code}/`, changes),
  syncSource: (code: string) => post<SyncResult>(`/sources/${code}/sync/`),

  // Connector setup (organization admins)
  connectorCatalog: () => get<ConnectorType[]>('/connectors/catalog/'),
  createConnector: (body: { name: string; connector_type: string; settings: Record<string, string> }) =>
    post<Source>('/connectors/', body),
  updateConnector: (code: string, body: { name?: string; settings?: Record<string, string> }) =>
    patch<Source>(`/connectors/${code}/`, body),
  testConnector: (code: string) => post<{ ok: boolean; detail: string }>(`/connectors/${code}/test/`),
  discoverObjects: (code: string) => post<{ objects: string[] }>(`/connectors/${code}/discover/`),
  discoverColumns: (code: string, object: string) =>
    post<{ object: string; columns: string[] }>(`/connectors/${code}/discover/`, { object }),
  saveMapping: (code: string, mapping: ConnectorMapping) => put<Source>(`/connectors/${code}/mapping/`, mapping),
  saveAccountsMapping: (code: string, mapping: AccountsMapping) =>
    put<Source>(`/connectors/${code}/accounts-mapping/`, mapping),
  removeAccountsMapping: (code: string) => request<Source>('DELETE', `/connectors/${code}/accounts-mapping/`),
  connectorDeletePreview: (code: string) =>
    get<{ name: string; records: number; products: number; customers: number; conversations: number; corrections: number }>(
      `/connectors/${code}/delete/`,
    ),
  deleteConnector: (code: string, confirm: string) => post<{ deleted: string }>(`/connectors/${code}/delete/`, { confirm }),
  connectorRuns: (code: string) => get<SyncRun[]>(`/connectors/${code}/runs/`),
  createApiKey: (code: string) => post<{ api_key: string; key_prefix: string }>(`/connectors/${code}/api-key/`),
  saveCustomerTable: (code: string, table: ConnectorMapping & { key?: string }) =>
    put<Source & { key: string }>(`/connectors/${code}/tables/`, table),
  setTableStatus: (code: string, keys: string[], status: 'active' | 'suspended') =>
    post<Source & { changed: number }>(`/connectors/${code}/tables/status/`, { keys, status }),
  tableRemovePreview: (code: string, keys: string[]) =>
    get<TableRemoval>(`/connectors/${code}/tables/remove/?keys=${keys.join(',')}`),
  removeTables: (code: string, keys: string[]) =>
    post<TableRemoval>(`/connectors/${code}/tables/remove/`, { keys, confirm: true }),
  profiling: (source: string) => get<ProfilingSummary>(`/profiling/?source=${encodeURIComponent(source)}`),
  profilingRecords: (source: string, checks: string[], page: number, pageSize: 10 | 50) =>
    get<ProfiledRecords>(
      `/profiling/records/?source=${encodeURIComponent(source)}&page=${page}&page_size=${pageSize}` +
        checks.map((c) => `&check=${encodeURIComponent(c)}`).join(''),
    ),
  rawSources: () => get<RawSources>('/raw/'),
  rawTables: (code: string) => get<{ code: string; name: string; tables: RawTable[] }>(`/raw/${code}/`),
  rawDiscover: (code: string) => post<{ tables: string[]; dropped: number }>(`/raw/${code}/discover/`),
  rawRead: (code: string, table: string) => post<RawTable>(`/raw/${code}/read/`, { table }),
  rawRemove: (code: string, table: string) =>
    post<{ table: string; rows: number; rules: number; fields: number }>(`/raw/${code}/remove/`, { table }),
  rawProof: (code: string, table: string, column: string, label: string, page: number, value?: string) =>
    get<CountProof>(
      `/raw/${code}/proof/?${new URLSearchParams({ table, column, label, page: String(page), ...(value === undefined ? {} : { value }) })}`,
    ),
  rawUniqueValues: (code: string, table: string, column: string, page: number) =>
    get<{ column: string; unique: number; page: number; page_size: number; results: { value: string; count: number }[] }>(
      `/raw/${code}/values/?${new URLSearchParams({ table, column, page: String(page) })}`,
    ),
  rawProfile: (code: string, table: string) =>
    get<RawTableProfile>(`/raw/${code}/profile/?table=${encodeURIComponent(table)}`),
  fieldMap: (code: string) => get<SourceMapping>(`/mapping/${code}/`),
  saveFieldMap: (code: string, mapping: MappingChoice) => put<{ saved: number }>(`/mapping/${code}/`, mapping),
  ruleExamples: (code: string, table: string, column: string, pattern: string, page: number) =>
    post<RuleExamples>(`/rules/${code}/examples/`, { table, column, pattern, page }),
  ruleColumns: (code: string, table: string) =>
    get<RuleColumns>(`/rules/${code}/?table=${encodeURIComponent(table)}`),
  ruleSuggest: (code: string, table: string, column: string, wish: string) =>
    post<RegexSuggestion>(`/rules/${code}/suggest/`, { table, column, wish }),
  rulePreview: (code: string, table: string, column: string, pattern: string) =>
    post<RulePreview>(`/rules/${code}/preview/`, { table, column, pattern }),
  ruleApply: (code: string, table: string, column: string, pattern: string) =>
    post<{ passed: number; failed: number; total: number }>(`/rules/${code}/`, { table, column, pattern }),
  // Ready-made rules for this connector's tables (Axis demo systems only): how many, and applying all of them.
  ruleRecommended: (code: string) =>
    get<{ tables: { table: string; rules: number; already: number }[]; total: number; already: number }>(
      `/rules/${code}/recommended/`,
    ),
  ruleApplyRecommended: (code: string) => post<{ applied: number; tables: number }>(`/rules/${code}/recommended/`),
  // A library regex for each mapped column with a fixed format, tried on the column's values. Applies nothing.
  ruleSuggested: (code: string, table: string) =>
    get<{
      table: string
      suggestions: {
        column: string
        field: string
        label: string
        name: string
        pattern: string
        matched: number
        filled: number
        empty: number
        current: string
      }[]
    }>(`/rules/${code}/suggested/?table=${encodeURIComponent(table)}`),
  // A regex for each of several columns; nothing is saved unless every rule is fine.
  ruleApplyMany: (code: string, table: string, rules: { column: string; pattern: string }[]) =>
    post<{ results: { column: string; passed: number; failed: number; total: number }[] }>(`/rules/${code}/`, {
      table,
      rules,
    }),
  ruleRemove: (code: string, table: string, column: string) =>
    post<{ removed: number }>(`/rules/${code}/remove/`, { table, column }),
  regexGenerate: (wish: string, history: { role: 'user' | 'assistant'; text: string; regex?: string }[] = []) =>
    post<RegexGeneration>('/regex/generate/', { wish, history }),
  // Lumina Assistant: questions about customers, answered by the model on our own servers.
  // Sent when the Lumina AI panel opens: the model starts reading its instructions so the first answer is quicker.
  assistantWarm: () => post<{ warming: boolean }>('/assistant/warm/', {}),
  assistantStatus: () => get<{ model: boolean }>('/assistant/status/'),
  assistantChat: (question: string, history: { role: 'user' | 'assistant'; text: string }[] = []) =>
    post<AssistantAnswer>('/assistant/chat/', { question, history }),
  // The same, streamed: onEvent gets {type: 'status'|'delta'|'reset', text?} while the answer is written; resolves
  // with the customer IDs it was about. Lines of JSON (application/x-ndjson) from /assistant/stream/.
  assistantStream: async (question: string, history: { role: 'user' | 'assistant'; text: string }[],
    onEvent: (event: AssistantStreamEvent) => void, signal?: AbortSignal,
    context?: AssistantContext): Promise<{ people: string[]; context?: AssistantContext; suggestions?: string[]; chart?: AssistantChart; source?: string; event?: number }> => {
    const response = await fetch(`${ORG_BASE}/api/assistant/stream/`, {
      method: 'POST',
      credentials: 'same-origin',
      // application/json too: Django REST framework checks Accept before the view runs, and its errors (sign-in,
      // rate limit) come back as JSON.
      headers: { Accept: 'application/x-ndjson, application/json', 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() },
      body: JSON.stringify({ question, history, context }),
      signal,
    })
    if (!response.ok || !response.body) {
      const data = await response.json().catch(() => ({}))
      if (response.status === 403 && data.detail === 'Authentication credentials were not provided.') {
        window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
      }
      throw new ApiError(response.status, data.detail ?? `Request failed (${response.status})`)
    }
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    for (;;) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value, { stream: !done })
      const lines = buffer.split('\n')
      buffer = done ? '' : lines.pop() ?? ''
      for (const line of lines) {
        if (!line.trim()) continue
        const event = JSON.parse(line) as AssistantStreamEvent
        if (event.type === 'error') throw new ApiError(400, event.detail ?? 'The assistant did not answer.')
        if (event.type === 'done') return { people: event.people ?? [], context: event.context, suggestions: event.suggestions, chart: event.chart, source: event.source, event: event.event }
        onEvent(event)
      }
      if (done) throw new ApiError(0, 'The answer was cut off. Please try again.')
    }
  },
  regexCheck: (pattern: string) => post<RegexCheck>('/regex/check/', { pattern }),
  regexLibrary: () => get<RegexLibrary>('/regex/library/'),
  regexSave: (name: string, pattern: string) => post<SavedRegex>('/regex/library/', { name, pattern }),
  regexDelete: (id: number) => request<void>('DELETE', `/regex/library/${id}/`),
  regexTest: (code: string, table: string, pattern: string) =>
    post<{ columns: { column: string; matched: number; filled: number }[] }>('/regex/test/', { code, table, pattern }),
  // A thumbs up or down on one AI answer (event: the id the answer came back with).
  assistantFeedback: (event: number, rating: 'up' | 'down', note = '') =>
    post<{ event: number; rating: string }>('/assistant/feedback/', { event, rating, note }),
  governance: (days: number) => get<GovernanceSummary>(`/governance/?days=${days}`),
  governanceLog: (params: { days: number; page: number; user?: string; feature?: string; outcome?: string }) =>
    get<{ total: number; page: number; pages: number; results: GovernanceRow[] }>(
      `/governance/log/?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]))}`,
    ),
  governanceCsv: async (days: number): Promise<Blob> => {
    const response = await fetchWhileWaking(`${ORG_BASE}/api/governance/log/?days=${days}&export=csv`, { credentials: 'same-origin' })
    if (!response.ok) throw new ApiError(response.status, `Export failed (${response.status})`)
    return response.blob()
  },
  sourceSetup: (code: string) => get<SourceSetup>(`/setup/${code}/`),
  silverTables: (code: string) => get<{ code: string; name: string; tables: SilverTable[] }>(`/silver/${code}/`),
  rawRows: (code: string, table: string, page: number) =>
    get<{ column_names: string[]; page: number; page_size: number; count: number; results: unknown[][] }>(
      `/raw/${code}/rows/?${new URLSearchParams({ table, page: String(page) })}`,
    ),
  people: (band: string, q: string, page: number, dim = '', below = '') =>
    get<PeoplePage>(`/people/?${new URLSearchParams({ band, q, page: String(page), dim, below })}`),
  qualitySummary: () => get<QualitySummary>('/people/quality/'),
  person: (id: string) => get<PersonDetail>(`/people/${encodeURIComponent(id)}/`),
  approveGolden: (id: string) => post<{ approved: boolean }>(`/people/${encodeURIComponent(id)}/approve/`),
  keepApart: (id: string, record: number) =>
    post<{ moved_to: string; stays: string; links: number }>(`/people/${encodeURIComponent(id)}/keep-apart/`, { record }),
  matchSettings: () => get<MatchSettingsInfo>('/settings/matching/'),
  saveMatchSettings: (values: MatchSettingsValues) =>
    put<{ settings: MatchSettingsValues; summary: MatchSummary['summary'] | null; job: MatchJob; started: boolean }>(
      '/settings/matching/',
      values,
    ),
  match: () => get<MatchSummary>('/match/'),
  matchRun: () => post<Partial<MatchSummary['summary']> & { job: MatchJob; started: boolean }>('/match/run/'),
  matchJob: () => get<{ job: MatchJob | null }>('/match/job/'),
  matchPairs: (show: string, q: string, page: number) =>
    get<{ count: number; page: number; page_size: number; results: MatchPairRow[] }>(
      `/match/pairs/?${new URLSearchParams({ show, q, page: String(page) })}`,
    ),
  matchPair: (id: number) => get<MatchPairRow>(`/match/pairs/${id}/`),
  matchDecide: (id: number, same: boolean) => post<MatchPairRow>(`/match/pairs/${id}/decide/`, { same }),
  silverRows: (code: string, table: string, show: 'passed' | 'rejected', page: number, failed = '') =>
    get<SilverRows>(
      `/silver/${code}/rows/?${new URLSearchParams({ table, show, page: String(page), ...(failed ? { failed } : {}) })}`,
    ),
  pipeline: () => get<Pipeline>('/pipeline/'),
  home: () => get<HomeSummary>('/home/'),
  connectorFiles: (code: string) => get<UploadedFile[]>(`/connectors/${code}/files/`),
  setFileStatus: (code: string, ids: number[], status: UploadedFile['status']) =>
    post<{ changed: number; files: UploadedFile[] }>(`/connectors/${code}/files/status/`, { ids, status }),
  fileRemovePreview: (code: string, ids: number[]) =>
    get<FileRemoval>(`/connectors/${code}/files/remove/?ids=${ids.join(',')}`),
  removeFiles: (code: string, ids: number[]) =>
    post<FileRemoval & { files: UploadedFile[] }>(`/connectors/${code}/files/remove/`, { ids, confirm: true }),
  // Several CSVs at once. Each file is checked on its own; the answer lists what was kept and what was refused.
  uploadConnectorFiles: async (code: string, files: File[]): Promise<UploadResult[]> => {
    const form = new FormData()
    for (const f of files) form.append('files', f)
    const response = await fetchWhileWaking(`${ORG_BASE}/api/connectors/${code}/upload/`, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { Accept: 'application/json', 'X-CSRFToken': csrfToken() },
      body: form,
    })
    const data = await response.json().catch(() => ({}))
    if (Array.isArray(data.files)) return data.files as UploadResult[]
    throw new ApiError(response.status, data.detail ?? `Upload failed (${response.status})`)
  },

  // Customers (people matching built, customer ID "C-10001")
  // filters: the super filter as URL parameters (?kyc=overdue&country=India&country=Singapore).
  customerBreakdown: (by: string, filters = '') =>
    get<CustomerBreakdown>(`/customers/breakdown/${withFilters(query({ by }), filters)}`),
  briefing: (person: string) => get<Briefing>(`/people/${encodeURIComponent(person)}/briefing/`),
  interactions: (person: string) => get<Interaction[]>(`/people/${encodeURIComponent(person)}/interactions/`),
  logInteraction: (person: string, body: NewInteraction) =>
    post<Interaction>(`/people/${encodeURIComponent(person)}/interactions/`, body),
  closeInteraction: (id: number, note: string) => post<Interaction>(`/interactions/${id}/close/`, { note }),
  openInteractions: () => get<Interaction[]>('/interactions/open/'),

  // Full PAN or CKYC number, with an audited reason (compliance officers and admins)
  reveal: (person: string, field: 'pan' | 'ckyc', reason: string) =>
    post<{ field: 'pan' | 'ckyc'; value: string }>(`/people/${encodeURIComponent(person)}/reveal/`, { field, reason }),
  recordConsent: (person: string, body: { purpose: string; status: string; channel: string; note: string }) =>
    post<{ purpose: string; status: string }>(`/people/${encodeURIComponent(person)}/consent/`, body),

  // Corrections (maker-checker)
  proposeCorrection: (person: string, body: { field: string; value: string; evidence_ref: string; reason: string }) =>
    post<PersonCorrection>(`/people/${encodeURIComponent(person)}/corrections/`, body),
  personCorrections: (person: string) =>
    get<PersonCorrection[]>(`/people/${encodeURIComponent(person)}/corrections/`),
  pendingCorrections: () => get<{ count: number; results: PersonCorrection[] }>('/people/corrections/'),
  approveCorrection: (id: number) => post<PersonCorrection>(`/people/corrections/${id}/approve/`),
  rejectCorrection: (id: number, note: string) =>
    post<PersonCorrection>(`/people/corrections/${id}/reject/`, { note }),
  // The steward's review queue: conflicts, low data quality and corrections waiting for a second person
  reviewQueue: (reason = '') => get<ReviewQueue>(`/people/review/${query({ reason })}`),

  // CSV download: the server builds the file (and writes the audit entry).
  exportCustomers: async (): Promise<Blob> => {
    const response = await fetchWhileWaking(`${ORG_BASE}/api/people/export/`, { credentials: 'same-origin' })
    if (!response.ok) {
      const data = await response.json().catch(() => ({}))
      throw new ApiError(response.status, data.detail ?? `Export failed (${response.status})`)
    }
    return response.blob()
  },

  // Audit log
  audit: (params: { action?: string; search?: string; page?: string }) =>
    get<Page<AuditEvent>>(`/audit/${query(params)}`),
}
