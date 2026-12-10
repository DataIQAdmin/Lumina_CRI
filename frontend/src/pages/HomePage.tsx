import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../api/client'
import type { HomeSummary } from '../api/types'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { Explain } from '../components/Explain'
import { Loader } from '../components/Loader'
import { ErrorAlert } from '../components/ui'

const n = (v: number) => v.toLocaleString('en-IN')
const pct = (part: number, whole: number) => (whole ? Math.round((part / whole) * 100) : 0)

function greeting() {
  const h = new Date().getHours()
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
}

type Slice = { key: string; label: string; value: number; tone: string }

// A ring split into slices, the total in the middle. Each slice also has a row in the legend, so colour is never
// the only cue.
function Donut({ slices, total, caption }: { slices: Slice[]; total: number; caption: string }) {
  const r = 52
  const c = 2 * Math.PI * r
  let at = 0
  const sum = slices.reduce((s, x) => s + x.value, 0)
  return (
    <div className="hd-donut">
      <svg viewBox="0 0 140 140" role="img" aria-label={`${total} ${caption}`}>
        <circle cx="70" cy="70" r={r} className="hd-ring-track" />
        {sum > 0 &&
          slices
            .filter((s) => s.value > 0)
            .map((s) => {
              const len = (s.value / sum) * c
              const gap = slices.filter((x) => x.value > 0).length > 1 ? 2 : 0
              const el = (
                <circle
                  key={s.key}
                  cx="70"
                  cy="70"
                  r={r}
                  className={`hd-ring ${s.tone}`}
                  strokeDasharray={`${Math.max(0, len - gap)} ${c}`}
                  strokeDashoffset={-at}
                />
              )
              at += len
              return el
            })}
      </svg>
      <div className="hd-donut-mid">
        <b className="num">{n(total)}</b>
        <span>{caption}</span>
      </div>
    </div>
  )
}

function Legend({ rows }: { rows: Slice[] }) {
  return (
    <ul className="hd-legend">
      {rows.map((r) => (
        <li key={r.key}>
          <i className={`hd-sw ${r.tone}`} aria-hidden="true" />
          <span>{r.label}</span>
          <b className="num">{n(r.value)}</b>
        </li>
      ))}
    </ul>
  )
}

// One bar split into parts, with the parts printed beside it ("7 · 3 · 0").
function Stack({ parts }: { parts: Slice[] }) {
  const sum = parts.reduce((s, x) => s + x.value, 0)
  return (
    <span className="hd-stack" aria-hidden="true">
      {parts.map((p) => (p.value ? <i key={p.key} className={p.tone} style={{ width: `${(p.value / (sum || 1)) * 100}%` }} /> : null))}
    </span>
  )
}

function Bars({ rows, tone = 'is-series' }: { rows: { key: string; label: ReactNode; value: number; tone?: string }[]; tone?: string }) {
  const max = Math.max(1, ...rows.map((r) => r.value))
  return (
    <ul className="hd-bars">
      {rows.map((r) => (
        <li key={r.key}>
          <span className="hd-bars-label">{r.label}</span>
          <span className="hd-track" aria-hidden="true">
            <i className={r.tone ?? tone} style={{ width: `${(r.value / max) * 100}%`, minWidth: r.value ? 3 : 0 }} />
          </span>
          <b className="num">{n(r.value)}</b>
        </li>
      ))}
    </ul>
  )
}

function Panel({ title, text, children, className = '' }: { title: string; text: string; children: ReactNode; className?: string }) {
  return (
    <section className={`card hd-card ${className}`}>
      <h2>{title}</h2>
      <p className="muted">{text}</p>
      {children}
    </section>
  )
}

// Months as columns, approved below and still open on top.
function Months({ months }: { months: HomeSummary['months'] }) {
  const max = Math.max(1, ...months.map((m) => m.approved + m.open))
  return (
    <>
      <div className="hd-cols" role="img" aria-label="Golden records by the month they last changed">
        {months.map((m) => {
          const all = m.approved + m.open
          const label = new Date(m.month).toLocaleString('en-IN', { month: 'short' })
          return (
            <div key={m.month} className="hd-col" title={`${label}: ${m.approved} approved, ${m.open} awaiting approval`}>
              <span className="hd-col-n num">{all || ''}</span>
              <span className="hd-col-bar" style={{ height: `${(all / max) * 100}%` }}>
                {m.open > 0 && <i className="is-warn" style={{ flexGrow: m.open }} />}
                {m.approved > 0 && <i className="is-good" style={{ flexGrow: m.approved }} />}
              </span>
              <span className="hd-col-m">{label}</span>
            </div>
          )
        })}
      </div>
      <div className="hd-keys">
        <span><i className="hd-sw is-good" /> Approved</span>
        <span><i className="hd-sw is-warn" /> Awaiting approval</span>
      </div>
    </>
  )
}

const BAND_TONE: Record<string, string> = { High: 'is-good', Good: 'is-good', Review: 'is-warn', Low: 'is-bad', 'Not scored': 'is-muted' }

// Home: how many customers reached the golden record, and how many are held back on the way. Every role sees this
// page, so it shows counts only: no customer details and nothing about connectors.
export function HomePage() {
  const { user } = useAuth()
  const home = useApi(() => api.home(), [])
  const can = (c: string) => (user?.capabilities as string[] | undefined)?.includes(c) ?? false
  const first = (user?.name ?? '').split(' ')[0]
  const d = home.data

  const header = (
    <header className="page-header">
      <div className="page-header-text">
        <h1>
          {greeting()}
          {first ? `, ${first}` : ''}
        </h1>
        <p>Your customers, their golden records, and what is still on its way.</p>
      </div>
    </header>
  )
  if (home.error) return (<>{header}<ErrorAlert message={home.error} /></>)
  if (!d) return (<>{header}<div className="card"><Loader kind="stack" label="Counting customers" size={44} /></div></>)

  const { rules, matching, approval } = d.held
  const awaiting = approval.draft - approval.changed
  const status: Slice[] = [
    { key: 'approved', label: 'Approved', value: d.approved, tone: 'is-good' },
    { key: 'draft', label: 'Awaiting first approval', value: awaiting, tone: 'is-warn' },
    { key: 'changed', label: 'Changed since approval', value: approval.changed, tone: 'is-alt' },
  ]
  const funnelMax = Math.max(1, ...d.funnel.map((f) => f.count))
  const drop: Record<string, ReactNode> = {
    clean: rules.rows ? <>{n(rules.rows)} rows held back by rules</> : null,
    golden: matching.customers ? <>{n(matching.customers)} customers in match review</> : null,
    approved: approval.draft ? <>{n(approval.draft)} awaiting approval</> : null,
  }

  return (
    <>
      {header}

      <div className="hm-stats">
        <div className="card hm-stat">
          <span className="muted">Customers</span>
          <b>{n(d.customers)}</b>
          <span className="muted text-sm">Real people, after matching</span>
        </div>
        <div className="card hm-stat">
          <span className="muted">Golden records</span>
          <b>{n(d.golden)}</b>
          <span className="muted text-sm">{pct(d.approved, d.golden)}% approved</span>
        </div>
        <div className="card hm-stat">
          <span className="muted">Held back</span>
          <b>
            <Explain title="Held back" text="Customers who have not reached an approved golden record yet: waiting in match review, or their golden record is not approved yet." calc="Customers − approved golden records">
              {n(Math.max(0, d.customers - d.approved))}
            </Explain>
          </b>
          <span className="muted text-sm">{n(rules.rows)} source rows failed rules</span>
        </div>
        <div className="card hm-stat">
          <span className="muted">Data quality</span>
          <b>{d.quality === null ? '–' : `${d.quality}%`}</b>
          <span className="muted text-sm">Average of golden records · target {d.quality_min}%</span>
        </div>
      </div>

      <section className="card hd-card">
        <h2>From source rows to golden records</h2>
        <p className="muted">Each step keeps what passes. What stops is held back below.</p>
        <ol className="hd-funnel">
          {d.funnel.map((f) => (
            <li key={f.key}>
              <span className="hd-funnel-label">{f.label}</span>
              <span className="hd-track" aria-hidden="true">
                <i className={f.key === 'approved' ? 'is-good' : f.key === 'golden' ? 'is-acc' : 'is-series'} style={{ width: `${(f.count / funnelMax) * 100}%`, minWidth: f.count ? 3 : 0 }} />
              </span>
              <b className="num">{n(f.count)}</b>
              <span className="hd-funnel-drop">{drop[f.key]}</span>
            </li>
          ))}
        </ol>
      </section>

      <section className="hd-held" aria-label="Held back before the golden record">
        <div className="card hd-stage">
          <span className="hd-step">1</span>
          <h3>Failed a quality rule</h3>
          <b className="num">{n(rules.rows)}</b>
          <p className="muted">source rows kept out because a value breaks its column rule</p>
          {rules.fields.length > 0 && (
            <div className="hd-chips">
              {rules.fields.map((f) => (
                <span key={f.field} className="hd-chip">{f.label} · {n(f.count)}</span>
              ))}
            </div>
          )}
          {can('manage_users') && <Link to="/silver" className="link text-sm">See rejected rows →</Link>}
        </div>
        <div className="card hd-stage">
          <span className="hd-step">2</span>
          <h3>Waiting for match review</h3>
          <b className="num">{n(matching.customers)}</b>
          <p className="muted">customers whose records may be the same person, waiting for a steward</p>
          <div className="hd-chips">
            <span className="hd-chip">{n(matching.review)} pairs to review</span>
            {matching.conflict > 0 && <span className="hd-chip is-bad">{n(matching.conflict)} with conflicts</span>}
          </div>
          {can('view_matches') && <Link to="/customers?tab=match" className="link text-sm">Open match review →</Link>}
        </div>
        <div className="card hd-stage">
          <span className="hd-step">3</span>
          <h3>Waiting for approval</h3>
          <b className="num">{n(approval.draft)}</b>
          <p className="muted">golden records built but not approved yet</p>
          <div className="hd-chips">
            {approval.changed > 0 && <span className="hd-chip">{n(approval.changed)} changed since approval</span>}
            {approval.conflict > 0 && <span className="hd-chip is-bad">{n(approval.conflict)} with conflicts</span>}
            {approval.quality > 0 && <span className="hd-chip">{n(approval.quality)} below quality target</span>}
            {approval.corrections > 0 && <span className="hd-chip">{n(approval.corrections)} with corrections</span>}
          </div>
          {can('view_matches') && <Link to="/approvals" className="link text-sm">Open approvals →</Link>}
        </div>
      </section>

      <div className="hd-grid">
        <Panel title="Golden records by status" text="Every customer's newest golden record">
          <Donut slices={status} total={d.golden} caption="golden records" />
          <Legend rows={status} />
        </Panel>

        <Panel title="Customers by trust" text="How far each customer's data can be trusted">
          <Bars rows={d.bands.map((b) => ({ key: b.band, label: b.band, value: b.count, tone: BAND_TONE[b.band] }))} />
          <div className="hd-sub">
            <span className="hd-sub-h">Match decisions</span>
            <div className="hd-stack-row">
              <Stack
                parts={[
                  { key: 'm', label: 'Matched', value: d.pairs.matched, tone: 'is-good' },
                  { key: 'r', label: 'In review', value: d.pairs.review, tone: 'is-warn' },
                  { key: 'x', label: 'Not the same', value: d.pairs.rejected, tone: 'is-bad' },
                ]}
              />
              <span className="num muted">
                {d.pairs.matched} · {d.pairs.review} · {d.pairs.rejected}
              </span>
            </div>
            <div className="hd-keys">
              <span><i className="hd-sw is-good" /> Matched</span>
              <span><i className="hd-sw is-warn" /> In review</span>
              <span><i className="hd-sw is-bad" /> Not the same</span>
            </div>
          </div>
        </Panel>

        <Panel title="Golden records over 12 months" text="By the month each record last changed">
          <Months months={d.months} />
        </Panel>

        <Panel title="Customers by number of sources" text="How many systems know each customer">
          <Bars rows={d.sources.map((s) => ({ key: String(s.sources), label: s.sources === 3 ? '3 or more' : s.sources === 1 ? '1 source' : '2 sources', value: s.count }))} />
        </Panel>

        <Panel title="Fields held back most" text="Fields whose only value is in a row that failed a rule">
          {rules.fields.length ? (
            <Bars rows={rules.fields.map((f) => ({ key: f.field, label: f.label, value: f.count, tone: 'is-warn' }))} />
          ) : (
            <p className="muted hd-empty">No field is held back right now.</p>
          )}
        </Panel>

        <Panel title="Customers" text="Find a customer and open their golden record">
          <div className="hd-cta">
            <b className="num">{n(d.customers)}</b>
            <span className="muted">customers · {n(d.approved)} approved</span>
            <Link to="/customers" className="btn btn-primary btn-sm">Open customers</Link>
          </div>
        </Panel>
      </div>
    </>
  )
}
