import { useState } from 'react'

import { api } from '../api/client'
import type { GovernanceSummary } from '../api/types'
import { useApi } from '../api/useApi'
import { Pager } from '../components/dq/kit'
import { Icon } from '../components/Icon'
import { Loader } from '../components/Loader'
import { n, Pill } from '../components/Lx'
import { useToast } from '../components/Toasts'
import { EmptyState, ErrorAlert } from '../components/ui'
import { formatRelative } from '../format'

const DAYS = [7, 30, 90]
const FEATURES: Record<string, string> = { assistant: 'Customers assistant', generate: 'Regex chat', suggest: 'Regex for a rule' }
const ROLES: Record<string, string> = {
  relationship_manager: 'Relationship manager',
  agent: 'Contact centre agent',
  steward: 'Data steward',
  compliance: 'Compliance officer',
  admin: 'Administrator',
}
const seconds = (ms: number | null) => (ms === null ? '—' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`)

// AI governance: how Lumina's AI is used, from the audit log. For compliance officers and administrators.
export function GovernancePage() {
  const [days, setDays] = useState(30)
  const data = useApi(() => api.governance(days), [days])
  const g = data.data

  return (
    <div className="gov">
      <div className="gov-head">
        <div>
          <h2>AI governance</h2>
          <p className="muted">How Lumina&apos;s AI is used: every question, who asked it, what it looked at and how it was rated.</p>
        </div>
        <div className="lx-seg" role="group" aria-label="Period">
          {DAYS.map((d) => (
            <button key={d} type="button" className={d === days ? 'is-on' : undefined} aria-pressed={d === days} onClick={() => setDays(d)}>
              {d} days
            </button>
          ))}
        </div>
      </div>
      {data.error && <ErrorAlert message={data.error} />}
      {!g && !data.error && <Loader kind="scan" label="Reading the AI audit log" />}
      {g && (
        <>
          <ModelStrip model={g.model} />
          <Usage g={g} />
          <div className="gov-grid">
            <Users users={g.users} />
            <Exposure exposure={g.exposure} />
          </div>
          <div className="gov-grid">
            <Quality quality={g.quality} />
            <Policy policy={g.policy} />
          </div>
          <Log days={days} users={g.users.map((u) => u.user)} />
        </>
      )}
    </div>
  )
}

function ModelStrip({ model }: { model: GovernanceSummary['model'] }) {
  const state = !model.enabled ? { tone: 'plain' as const, text: 'Switched off' }
    : model.internal === false ? { tone: 'bad' as const, text: 'Refused: address is outside our network' }
    : model.online ? { tone: 'ok' as const, text: 'Online' } : { tone: 'warn' as const, text: 'Not answering' }
  return (
    <section className="card gov-strip">
      <span className="gov-strip-item">
        <Icon name="sliders" size={16} />
        <span><small>AI model</small><b>{model.model || 'None set up'}</b></span>
      </span>
      <span className="gov-strip-item">
        <span><small>Status</small><Pill tone={state.tone}>{state.text}</Pill></span>
      </span>
      <span className="gov-strip-item">
        <span><small>Runs on</small><b>{model.host || '—'}{model.internal ? ' (our network)' : ''}</b></span>
      </span>
      <span className="gov-strip-item">
        <span><small>Customer data sent outside</small><b className="gov-good">Never</b></span>
      </span>
    </section>
  )
}

function Usage({ g }: { g: GovernanceSummary }) {
  const u = g.usage
  const peak = Math.max(1, ...u.per_day.map((d) => d.model + d.quick + d.errors))
  return (
    <section className="card">
      <div className="hm-h"><h2>Usage</h2><span className="muted text-sm">Last {g.days} days</span></div>
      <div className="gov-stats">
        <Stat label="Questions" value={n(u.questions)} />
        <Stat label="Answered by the AI model" value={n(u.model)} />
        <Stat label="Quick answers (no AI)" value={n(u.quick)} />
        <Stat label="Errors or refusals" value={n(u.errors)} tone={u.errors ? 'warn' : undefined} />
        <Stat label="Average answer time" value={seconds(u.avg_ms)} hint={u.slowest_ms !== null ? `slowest ${seconds(u.slowest_ms)}` : undefined} />
      </div>
      {u.questions === 0 ? (
        <p className="muted text-sm hm-empty">No AI questions in this period.</p>
      ) : (
        <>
          <div className="gov-chart" role="img" aria-label="Questions per day">
            {u.per_day.map((d) => (
              <span key={d.day} className="gov-col" title={`${d.day}: ${d.model} AI · ${d.quick} quick · ${d.errors} errors`}>
                <i className="is-err" style={{ height: `${(d.errors / peak) * 100}%` }} />
                <i className="is-quick" style={{ height: `${(d.quick / peak) * 100}%` }} />
                <i className="is-ai" style={{ height: `${(d.model / peak) * 100}%` }} />
              </span>
            ))}
          </div>
          <div className="gov-legend text-sm muted">
            <span><i className="is-ai" /> AI model</span>
            <span><i className="is-quick" /> Quick answer</span>
            <span><i className="is-err" /> Error</span>
          </div>
          <div className="gov-chips">
            {u.features.map((f) => <span key={f.feature} className="gov-chip">{FEATURES[f.feature] ?? f.feature} · {n(f.count)}</span>)}
            {u.tools.map((t) => <span key={t.tool} className="gov-chip is-soft"><code>{t.tool}</code> · {n(t.count)}</span>)}
          </div>
        </>
      )}
    </section>
  )
}

function Stat({ label, value, hint, tone }: { label: string; value: string; hint?: string; tone?: 'warn' }) {
  return (
    <div className={`gov-stat${tone ? ` is-${tone}` : ''}`}>
      <span className="muted text-sm">{label}</span>
      <b>{value}</b>
      {hint && <small className="muted">{hint}</small>}
    </div>
  )
}

function Users({ users }: { users: GovernanceSummary['users'] }) {
  return (
    <section className="card">
      <div className="hm-h"><h2>Who used it</h2></div>
      {users.length === 0 ? <p className="muted text-sm hm-empty">Nobody yet.</p> : users.map((u) => (
        <div key={u.user} className="hm-row">
          <div className="hm-grow">
            <b>{u.user}</b>
            <span className="muted text-sm">{ROLES[u.role] ?? u.role}{u.last ? ` · last ${formatRelative(u.last)}` : ''}</span>
          </div>
          <span className="num">{n(u.questions)}</span>
        </div>
      ))}
    </section>
  )
}

function Exposure({ exposure }: { exposure: GovernanceSummary['exposure'] }) {
  return (
    <section className="card">
      <div className="hm-h"><h2>Customer data</h2></div>
      <div className="gov-stats is-two">
        <Stat label="Customers looked at" value={n(exposure.customers)} hint={`${n(exposure.looked_up)} look-ups`} />
        <Stat label="Blocked by safety rules" value={n(exposure.blocked + exposure.denied)}
          hint={`${n(exposure.blocked)} outside model · ${n(exposure.denied)} not allowed`} tone={exposure.blocked + exposure.denied ? 'warn' : undefined} />
      </div>
      {exposure.top.length > 0 && (
        <>
          <div className="gov-sub">Looked at most often</div>
          {exposure.top.map((p) => (
            <div key={p.person} className="hm-row">
              <span className="hm-grow"><b>{p.person}</b></span>
              <span className="num">{n(p.count)}</span>
            </div>
          ))}
        </>
      )}
    </section>
  )
}

function Quality({ quality }: { quality: GovernanceSummary['quality'] }) {
  const total = quality.up + quality.down
  return (
    <section className="card">
      <div className="hm-h">
        <h2>Answer ratings</h2>
        <span className="muted text-sm">{total ? `${Math.round((quality.up / total) * 100)}% rated good` : 'No ratings yet'}</span>
      </div>
      <div className="gov-stats is-two">
        <Stat label="👍 Good answers" value={n(quality.up)} />
        <Stat label="👎 Bad answers" value={n(quality.down)} tone={quality.down ? 'warn' : undefined} />
      </div>
      {quality.latest_down.length > 0 && (
        <>
          <div className="gov-sub">Latest answers rated bad: check these</div>
          {quality.latest_down.map((d) => (
            <div key={d.event} className="hm-row">
              <div className="hm-grow">
                <b>{d.question || '(question not kept)'}</b>
                <span className="muted text-sm">{d.user} · {formatRelative(d.at)}{d.note ? ` · “${d.note}”` : ''}</span>
              </div>
            </div>
          ))}
        </>
      )}
    </section>
  )
}

function Policy({ policy }: { policy: string[] }) {
  return (
    <section className="card">
      <div className="hm-h"><h2>Rules in force</h2></div>
      <ul className="gov-policy">
        {policy.map((p) => (
          <li key={p}><Icon name="check" size={14} /> <span>{p}</span></li>
        ))}
      </ul>
    </section>
  )
}

function Log({ days, users }: { days: number; users: string[] }) {
  const toast = useToast()
  const [page, setPage] = useState(1)
  const [user, setUser] = useState('')
  const [outcome, setOutcome] = useState('')
  const [feature, setFeature] = useState('')
  const rows = useApi(() => api.governanceLog({ days, page, user, outcome, feature }), [days, page, user, outcome, feature])
  const download = async () => {
    try {
      const blob = await api.governanceCsv(days)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `lumina-ai-log-${days}-days.csv`
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      toast('error', (e as Error).message)
    }
  }
  const filter = (set: (v: string) => void) => (e: React.ChangeEvent<HTMLSelectElement>) => {
    set(e.target.value)
    setPage(1)
  }
  const d = rows.data

  return (
    <section className="card">
      <div className="hm-h">
        <h2>Question log</h2>
        <div className="row gov-filters">
          <select className="select" aria-label="User" value={user} onChange={filter(setUser)}>
            <option value="">Everyone</option>
            {users.map((u) => <option key={u} value={u}>{u}</option>)}
          </select>
          <select className="select" aria-label="Feature" value={feature} onChange={filter(setFeature)}>
            <option value="">All features</option>
            {Object.entries(FEATURES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select className="select" aria-label="Result" value={outcome} onChange={filter(setOutcome)}>
            <option value="">All results</option>
            <option value="ok">Answered</option>
            <option value="error">Errors and refusals</option>
          </select>
          <button type="button" className="btn btn-sm" onClick={download}>
            <Icon name="file" size={14} /> Export CSV
          </button>
        </div>
      </div>
      {rows.error && <ErrorAlert message={rows.error} />}
      {!d && !rows.error && <Loader kind="scan" label="Loading questions" />}
      {d && d.results.length === 0 && (
        <EmptyState icon="audit" title="No questions">Nothing matches these filters in this period.</EmptyState>
      )}
      {d && d.results.length > 0 && (
        <>
          <div className="table-wrap">
            <table className="sx-table gov-log">
              <thead>
                <tr><th>When</th><th>Who</th><th>Question</th><th>Model</th><th>Customers</th><th>Time</th><th>Result</th></tr>
              </thead>
              <tbody>
                {d.results.map((r) => (
                  <tr key={r.id}>
                    <td className="muted text-sm" title={r.at}>{formatRelative(r.at)}</td>
                    <td><b>{r.user}</b><br /><small className="muted">{ROLES[r.role] ?? r.role}</small></td>
                    <td className="gov-q">
                      <span>{r.question || '—'}</span>
                      <small className="muted">{FEATURES[r.feature] ?? r.feature}{r.tools.length ? ` · ${r.tools.join(', ')}` : ''}</small>
                    </td>
                    <td className="text-sm">{r.model.startsWith('none') ? <span className="muted">No AI</span> : r.model}</td>
                    <td className="text-sm">{r.people.length ? r.people.join(', ') : <span className="muted">—</span>}</td>
                    <td className="num text-sm">{seconds(r.ms)}</td>
                    <td>
                      {r.outcome === 'ok' ? <Pill tone="ok">Answered</Pill> : <Pill tone={r.blocked ? 'bad' : 'warn'}>{r.blocked ? 'Blocked' : 'Error'}</Pill>}
                      {r.rating && <span className="gov-rating" title={`Rated ${r.rating}`}>{r.rating === 'up' ? '👍' : '👎'}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager page={d.page} pages={d.pages} onPage={setPage} text={`${n(d.total)} questions`} />
        </>
      )}
    </section>
  )
}
