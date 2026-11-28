import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { api } from '../../api/client'
import type { PersonDetail, TrustBand } from '../../api/types'
import { useApi } from '../../api/useApi'
import { Bar, Pager } from '../dq/kit'
import { Explain } from '../Explain'
import { Icon } from '../Icon'
import { Loader } from '../Loader'
import { n, Pill } from '../Lx'
import { ErrorAlert } from '../ui'
import { DIMENSIONS, QualityBars } from './Quality'

const BANDS: { band: TrustBand; label: string; range: string; tone: 'ok' | 'warn' | 'bad' | 'plain' }[] = [
  { band: 'High', label: 'High', range: '90–100', tone: 'ok' },
  { band: 'Good', label: 'Good', range: '75–89', tone: 'ok' },
  { band: 'Review', label: 'Review', range: '50–74', tone: 'warn' },
  { band: 'Low', label: 'Low (quarantine)', range: 'below 50', tone: 'bad' },
]
const toneOf = (band: string) => BANDS.find((b) => b.band === band)?.tone ?? 'plain'
export const BAND_TONE: Record<string, 'ok' | 'warn' | 'bad' | 'plain'> = { High: 'ok', Good: 'ok', Review: 'warn', Low: 'bad' }
const barTone = (score: number | null) => (score === null ? undefined : score >= 75 ? 'good' : score >= 50 ? 'warn' : 'bad')
const RULES: { key: keyof PersonDetail['records'][number]['parts']; label: string; how: string }[] = [
  { key: 'uniqueness', label: 'Uniqueness', how: '100 no duplicate · 50 waiting for review · 0 duplicate in the same system' },
  { key: 'recency', label: 'Recency', how: 'Last updated: 0–30 days 100 · 31–90 80 · 91–180 60 · 181–365 40 · older 20' },
  { key: 'completeness', label: 'Completeness', how: 'Needed fields filled, out of 7' },
  { key: 'consistency', label: 'Consistency', how: 'Name, date of birth, PAN and Aadhaar agree with the other systems' },
  { key: 'accuracy', label: 'Accuracy', how: "The customer's rows that pass every format rule" },
]
const HOW = 'Five rules, weighted as set on Settings (the trust score document uses 20% each): uniqueness, recency, completeness, consistency and accuracy. A person scores the average of their records. A high score never overrides an unresolved match, conflicting identity details or a PAN or Aadhaar that failed its rule: these keep the band at Review.'

// Trust scores: every person, lowest first, with the five rules behind each score.
export function TrustTab() {
  const [band, setBand] = useState('')
  const [q, setQ] = useState('')
  const [page, setPage] = useState(1)
  const [dim, setDim] = useState('') // show only people below the quality floor on this dimension
  const navigate = useNavigate()
  const open = (person: string) => navigate(`/customers/${encodeURIComponent(person)}`)
  const data = useApi(() => api.people(band, q.trim(), page, dim), [band, q, page, dim])
  const d = data.data
  const pages = d ? Math.max(1, Math.ceil(d.count / d.page_size)) : 1
  const pick = (b: string) => {
    setBand(b === band ? '' : b)
    setPage(1)
  }

  if (data.error) return <ErrorAlert message={data.error} />
  if (!d) return <Loader kind="scan" label="Loading trust scores" />
  const total = Object.values(d.bands).reduce((a, x) => a + x, 0)

  return (
    <>
      <div className="hm-stats tr-bands">
        {BANDS.map((b) => (
          <button key={b.band} type="button" className={`card hm-stat tr-band is-${b.tone}${band === b.band ? ' is-on' : ''}`} aria-pressed={band === b.band} onClick={() => pick(b.band)}>
            <span className="muted">
              {b.label} <small>{b.range}</small>
            </span>
            <b>{n(d.bands[b.band] ?? 0)}</b>
            <span className="muted text-sm">{total ? `${Math.round((100 * (d.bands[b.band] ?? 0)) / total)}% of people` : '—'}</span>
          </button>
        ))}
      </div>

      <section className="card">
        <div className="hm-h">
          <span className="dq-summary">
            <Explain title="Trust score" text={HOW} calc={RULES.map((r) => `${r.label} × ${d.weights?.[r.key] ?? 20}%`).join('\n') + `\nAverage now: ${d.average ?? '—'}`}>
              <b>How the trust score works</b>
            </Explain>
            {band && (
              <button type="button" className="btn btn-sm tr-clear" onClick={() => pick(band)}>
                {band} only <Icon name="x" size={13} />
              </button>
            )}
          </span>
          <label className="qx-filters text-sm">
            Low on
            <select
              aria-label="Show people low on a data quality dimension"
              value={dim}
              onChange={(e) => {
                setDim(e.target.value)
                setPage(1)
              }}
            >
              <option value="">Any quality</option>
              <option value="overall">Overall quality</option>
              {DIMENSIONS.map((d) => (
                <option key={d.key} value={d.key}>
                  {d.label}
                </option>
              ))}
            </select>
          </label>
          <label className="lx-search">
            <Icon name="search" size={15} />
            <input
              placeholder="Search name or ID"
              aria-label="Search name or ID"
              value={q}
              onChange={(e) => {
                setQ(e.target.value)
                setPage(1)
              }}
            />
          </label>
        </div>
        <div className="table-wrap">
          <table className="sx-table">
            <thead>
              <tr>
                <th>Person</th>
                <th style={{ width: 190 }}>Trust score</th>
                <th>Data quality</th>
                <th>Found in</th>
                <th>Holds it back</th>
                <th aria-label="Open" />
              </tr>
            </thead>
            <tbody>
              {d.results.map((x) => (
                <tr key={x.person} tabIndex={0} onClick={() => open(x.person)} onKeyDown={(e) => e.key === 'Enter' && open(x.person)}>
                  <td className="is-main">
                    <span className="cu-side">
                      <b>
                        {x.name || 'No name'} {x.approved && <Pill tone="ok">Approved</Pill>}
                      </b>
                      <small>{x.person}</small>
                    </span>
                  </td>
                  <td data-label="Trust score">
                    <span className="dq-filled">
                      <Bar value={x.score ?? 0} tone={barTone(x.score)} />
                      <b className="num">{x.score ?? '—'}</b>
                      <Pill tone={toneOf(x.band)}>{x.band}</Pill>
                    </span>
                  </td>
                  <td data-label="Data quality">
                    <QualityBars dq={x.dq} floor={d.quality_min} />
                  </td>
                  <td data-label="Found in">
                    <span className="tr-chips">
                      {x.sources.map((s) => (
                        <span key={`${s.source}:${s.key}`} className="tr-chip" title={`${s.source} · ${s.key}`}>
                          {s.source} <b>{s.score ?? '—'}</b>
                        </span>
                      ))}
                    </span>
                  </td>
                  <td data-label="Holds it back">{x.holds.length ? <span className="is-bad-text text-sm">{x.holds.join('; ')}</span> : <span className="muted text-sm">—</span>}</td>
                  <td className="dq-go">
                    <Icon name="chevron-right" size={16} />
                  </td>
                </tr>
              ))}
              {d.results.length === 0 && (
                <tr>
                  <td colSpan={6} className="muted sx-empty">
                    No person matches.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <Pager page={page} pages={pages} onPage={setPage} text={`${n(d.count)} people · lowest score first`} />
      </section>
    </>
  )
}

// The five rules of one record: score, its weight (20% each by default, set on Settings), its points, and why.
export function RulesTable({ record: r, weights }: { record: PersonDetail['records'][number]; weights?: Record<string, number> }) {
  const w = (key: string) => weights?.[key] ?? 20
  const share = (key: (typeof RULES)[number]['key']) => ((r.parts[key].score * w(key)) / 100).toFixed(1).replace(/\.0$/, '')
  return (
    <div className="table-wrap">
      <table className="lx-mini tr-rules">
        <thead>
          <tr>
            <th>Rule</th>
            <th className="num">Score</th>
            <th className="num">Weight</th>
            <th className="num">Points</th>
            <th>Why</th>
          </tr>
        </thead>
        <tbody>
          {RULES.map((rule) => {
            const part = r.parts[rule.key]
            return (
              <tr key={rule.key}>
                <td className="is-main">
                  <Explain title={rule.label} text={rule.how}>
                    {rule.label}
                  </Explain>
                </td>
                <td className="num" data-label="Score">
                  <b className={part.score >= 75 ? 'is-good-text' : part.score >= 50 ? undefined : 'is-bad-text'}>{part.score}</b>
                </td>
                <td className="num muted" data-label="Weight">{w(rule.key)}%</td>
                <td className="num" data-label="Points">{share(rule.key)}</td>
                <td className="text-sm tr-why">{part.why}</td>
              </tr>
            )
          })}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={3}>
              <b>Trust score</b>
            </td>
            <td className="num">
              <b>{r.trust}</b>
            </td>
            <td className="muted text-sm">{RULES.map((rule) => share(rule.key)).join(' + ')}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  )
}

