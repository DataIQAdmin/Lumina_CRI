import { useState } from 'react'

import { api } from '../api/client'
import { useApi } from '../api/useApi'
import { useCan } from '../auth/AuthContext'
import { BreakdownCard, type Filters } from '../components/BreakdownCard'
import { DIMENSIONS, qualityTone } from '../components/customers/Quality'
import { Bar, Head } from '../components/dq/kit'
import { Explain } from '../components/Explain'
import { Loader } from '../components/Loader'
import { n } from '../components/Lx'
import { ErrorAlert } from '../components/ui'

// Data quality across every customer: the average of each of the six dimensions, how many golden records fall
// below the floor set on Settings, and the fields that pull scores down most often. Counts only.
// Administrators also see the customer breakdown chart (by country and other facts).
export function QualityPage() {
  const data = useApi(() => api.qualitySummary(), [])
  const canChart = useCan('view_breakdown')
  const d = data.data

  if (data.error) return <ErrorAlert message={data.error} />
  if (!d) return <Loader kind="scan" label="Adding up data quality" />
  const overall = d.dimensions.find((x) => x.key === 'overall')

  return (
    <>
      <Head
        title="Data quality"
        text={`${n(d.records)} golden records. A record scoring below ${d.quality_min} on any dimension goes to the review queue.`}
      />
      <div className="hm-stats">
        <div className="card hm-stat">
          <span className="muted">Overall</span>
          <b>{overall?.average ?? '—'}</b>
          <span className="muted text-sm">{n(overall?.below ?? 0)} below {d.quality_min}</span>
        </div>
        {DIMENSIONS.map((dim) => {
          const x = d.dimensions.find((y) => y.key === dim.key)
          return (
            <div key={dim.key} className="card hm-stat">
              <Explain title={dim.label} text={dim.how}>
                <span className="muted">{dim.label}</span>
              </Explain>
              <b>{x?.average ?? '—'}</b>
              {x?.average !== null && x?.average !== undefined && <Bar value={x.average} tone={qualityTone(x.average, d.quality_min)} />}
              <span className="muted text-sm">
                {x && x.scored ? `${n(x.below)} of ${n(x.scored)} below ${d.quality_min}` : 'Nothing to judge by yet'}
              </span>
            </div>
          )
        })}
      </div>

      <section className="card">
        <div className="hm-h">
          <h2>Fields that pull scores down</h2>
          <span className="muted text-sm">Number of golden records</span>
        </div>
        <div className="table-wrap">
          <table className="sx-table">
            <thead>
              <tr>
                <th>Field</th>
                <th>Missing</th>
                <th>Not confirmed</th>
                <th>Sources disagree</th>
                <th>Identity conflict</th>
              </tr>
            </thead>
            <tbody>
              {d.fields.map((f) => (
                <tr key={f.field}>
                  <td className="is-main">
                    <b>{f.label}</b>
                  </td>
                  <td data-label="Missing" className="num">{n(f.missing)}</td>
                  <td data-label="Not confirmed" className="num">{n(f.unconfirmed)}</td>
                  <td data-label="Sources disagree" className="num">{n(f.disagree)}</td>
                  <td data-label="Identity conflict" className="num">{n(f.conflicts)}</td>
                </tr>
              ))}
              {d.fields.length === 0 && (
                <tr>
                  <td colSpan={5} className="muted sx-empty">
                    No field pulls a score down. Run matching to score new data.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      {canChart && <CustomerChart />}
    </>
  )
}

function CustomerChart() {
  const [by, setBy] = useState('country')
  const [filters, setFilters] = useState<Filters>({})
  const query = new URLSearchParams(Object.entries(filters).flatMap(([k, values]) => (values ?? []).map((v) => [k, v]))).toString()
  const data = useApi(() => api.customerBreakdown(by, query), [by, query])
  return (
    <BreakdownCard
      description="How many customers come from each country. Pick another fact to split by, or click a bar to filter the chart."
      data={data.data}
      error={data.error}
      filters={filters}
      onBy={setBy}
      onFilters={setFilters}
    />
  )
}
