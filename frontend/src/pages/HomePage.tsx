import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../api/client'
import type { AuditEvent } from '../api/types'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { Explain } from '../components/Explain'
import { Icon, type IconName } from '../components/Icon'
import { formatRelative } from '../format'

const n = (v: number) => v.toLocaleString('en-IN')

type Attention = { icon: IconName; tone: 'bad' | 'warn' | 'acc'; title: string; detail: string; action: string; to: string }

function greeting() {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
}

// Home: how far the bank's data has come, what needs attention, and what happened lately.
export function HomePage() {
  const { user } = useAuth()
  const counts = useApi(() => api.pipeline(), [])
  const sources = useApi(() => api.sources(), [])
  const activity = useApi(() => api.audit({}), [])
  const quality = useApi(() => api.qualitySummary(), [])
  const review = useApi(() => api.reviewQueue(), [])
  const [attention, setAttention] = useState<Attention[] | null>(null)

  // Tables that need a look, most problems first, plus systems that cannot connect.
  useEffect(() => {
    let live = true
    api.rawSources().then(async ({ sources: raw }) => {
      const found: (Attention & { weight: number })[] = []
      const withTables = raw.filter((x) => x.tables > 0)
      // All connectors at once, not one after another.
      const all = await Promise.all(withTables.map((s) => api.rawTables(s.code).catch(() => null)))
      for (const [i, s] of withTables.entries()) {
        const t = all[i]
        t?.tables
          .filter((x) => x.to_check)
          .forEach((x) =>
            found.push({
              icon: 'alert',
              tone: 'warn',
              title: `${x.name}: ${x.to_check} column${x.to_check === 1 ? ' needs' : 's need'} attention`,
              detail: s.name,
              action: 'Open',
              to: `/studio/data/profiling?${new URLSearchParams({ source: s.code, table: x.name })}`,
              weight: x.to_check ?? 0,
            }),
          )
      }
      if (live) setAttention(found.sort((a, b) => b.weight - a.weight).slice(0, 5))
    }, () => live && setAttention([]))
    return () => {
      live = false
    }
  }, [])

  const c = counts.data
  const all = sources.data?.results ?? []
  const off = all.filter((s) => !s.enabled)
  const failed = all.filter((s) => s.enabled && s.last_run?.status && s.last_run.status !== 'ok')
  const golden = quality.data?.records ?? 0
  const toReview = review.data?.count ?? 0
  const steps = [
    { done: all.length > 0, title: 'Connect a source', detail: sources.data ? `${n(all.length)} connected` : '…', action: 'Add another', to: '/studio/data/sources' },
    { done: (c?.tables ?? 0) > 0, title: 'Profile source data', detail: c ? `${n(c.tables)} tables checked` : '…', action: 'Open profiling', to: '/studio/data/profiling' },
    { done: (c?.rules ?? 0) > 0, title: 'Apply quality rules', detail: c ? `${n(c.rules)} format rule${c.rules === 1 ? '' : 's'}` : '…', action: 'Manage rules', to: '/studio/data/rules' },
    {
      done: golden > 0,
      title: 'Customers and golden records',
      detail: quality.data ? (golden ? `${n(golden)} golden records · ${n(toReview)} to review` : 'Run matching to build them') : '…',
      action: 'Open customers',
      to: '/customers',
    },
  ]
  const next = steps.findIndex((s) => !s.done)
  const items: Attention[] = [
    ...off.map((s) => ({ icon: 'connectors' as IconName, tone: 'bad' as const, title: `${s.name} is switched off`, detail: 'Lumina is not reading it', action: 'Open', to: `/connectors/${s.code}` })),
    ...(attention ?? []),
  ]
  const first = (user?.name ?? '').split(' ')[0]

  return (
    <>
      <header className="page-header">
        <div className="page-header-text">
          <h1>
            {greeting()}
            {first ? `, ${first}` : ''}
          </h1>
          <p>Here is the current state of your data operations.</p>
        </div>
      </header>

      <section className="card">
        <div className="hm-h">
          <h2>Your progress</h2>
          <span className="muted text-sm">
            {steps.filter((s) => s.done).length} of {steps.length} steps done
          </span>
        </div>
        <div className="hm-steps">
          {steps.map((s, i) => (
            <div key={s.title} className={`hm-step${s.done ? ' is-done' : i === next ? ' is-now' : ''}`}>
              <span className="hm-dot">{s.done ? <Icon name="check" size={14} /> : i + 1}</span>
              <div>
                <b>{s.title}</b>
                <p>{s.detail}</p>
                <Link to={s.to} className="link text-sm">
                  {s.action} →
                </Link>
              </div>
            </div>
          ))}
        </div>
      </section>

      <div className="hm-stats">
        <div className="card hm-stat">
          <span className="muted">Sources</span>
          <b>{sources.data ? n(all.length) : '…'}</b>
          <span className="muted text-sm">{[failed.length && `${failed.length} last sync failed`, off.length && `${off.length} switched off`].filter(Boolean).join(' · ') ||
              'All switched on'}</span>
        </div>
        <div className="card hm-stat">
          <span className="muted">Tables checked</span>
          <b>
            {c ? (
              <Explain title="Tables checked" text="Tables whose columns Lumina has counted. Only the tables someone chose are checked.">
                {n(c.tables)}
              </Explain>
            ) : '…'}
          </b>
          <span className="muted text-sm">Across every source</span>
        </div>
        <div className="card hm-stat">
          <span className="muted">Format rules</span>
          <b>{c ? n(c.rules) : '…'}</b>
          <span className="muted text-sm">Say what a correct value looks like</span>
        </div>
        <div className="card hm-stat">
          <span className="muted">Clean rows</span>
          <b>
            {c ? (
              <Explain title="Clean rows" text="Rows that pass every format rule on their table. Rows that break a rule are held back." calc="Counted on tables that have rules">
                {n(c.silver)}
              </Explain>
            ) : '…'}
          </b>
          <span className="muted text-sm">Rows that pass all table rules</span>
        </div>
      </div>

      <div className="hm-grid">
        <section className="card">
          <div className="hm-h">
            <h2>Needs your attention</h2>
          </div>
          {attention === null && <p className="muted hm-empty">Looking…</p>}
          {attention !== null && items.length === 0 && <p className="muted hm-empty">Nothing needs attention right now.</p>}
          {items.map((t) => (
            <div key={t.title} className="hm-row">
              <span className={`hm-ic is-${t.tone}`}>
                <Icon name={t.icon} size={17} />
              </span>
              <div className="hm-grow">
                <b>{t.title}</b>
                <span className="muted text-sm">{t.detail}</span>
              </div>
              <Link to={t.to} className="btn btn-sm">
                {t.action}
              </Link>
            </div>
          ))}
        </section>
        <section className="card">
          <div className="hm-h">
            <h2>Recent activity</h2>
          </div>
          {!activity.data && <p className="muted hm-empty">Loading…</p>}
          {activity.data?.results.length === 0 && <p className="muted hm-empty">Nothing yet.</p>}
          {activity.data?.results.slice(0, 6).map((a: AuditEvent) => (
            <div key={a.id} className="hm-row">
              <span className="hm-ic is-acc">
                <Icon name="audit" size={16} />
              </span>
              <div className="hm-grow">
                <b>{a.action_label}</b>
                <span className="muted text-sm">
                  {a.actor_name || 'System'} · {formatRelative(a.at)}
                </span>
              </div>
            </div>
          ))}
        </section>
      </div>
    </>
  )
}
