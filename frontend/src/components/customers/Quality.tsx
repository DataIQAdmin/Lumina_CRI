import type { GoldenQuality, QualityDimension } from '../../api/types'
import { Bar } from '../dq/kit'
import { Explain } from '../Explain'

// The six data quality dimensions of a golden record (backend matching/quality.py), in display order.
export const DIMENSIONS: { key: QualityDimension; label: string; short: string; how: string }[] = [
  { key: 'completeness', label: 'Completeness', short: 'Co', how: 'Of the 7 fields a customer needs (name, date of birth, PAN, Aadhaar, mobile, email, address), how many have a value.' },
  { key: 'validity', label: 'Validity', short: 'Va', how: "Of the person's source rows, how many passed their column rules. The rest were held back." },
  { key: 'accuracy', label: 'Accuracy', short: 'Ac', how: 'Of the values two or more sources hold, or that were corrected, how many are confirmed: by an approved correction, or another source holds the same value.' },
  { key: 'consistency', label: 'Consistency', short: 'Cs', how: 'Of the fields two or more sources hold, how many they all agree on.' },
  { key: 'uniqueness', label: 'Uniqueness', short: 'Un', how: '100 when no possible duplicate of this person waits for review, else 0.' },
  { key: 'integrity', label: 'Integrity', short: 'In', how: 'Of the identity fields (PAN, Aadhaar, date of birth, CKYC), how many have no conflict between sources, and every value traces back to a source record or an approved correction.' },
]

export const qualityTone = (v: number | null | undefined, floor = 70) =>
  v === null || v === undefined ? undefined : v >= Math.max(floor, 90) ? 'good' : v >= floor ? 'warn' : 'bad'

// Six small bars in one line, for a table cell. Empty dimensions (nothing to judge by) show a dash.
export function QualityBars({ dq, floor = 70 }: { dq?: Partial<Record<QualityDimension, number | null>>; floor?: number }) {
  if (!dq || DIMENSIONS.every((d) => dq[d.key] === null || dq[d.key] === undefined)) return <span className="muted text-sm">Not scored</span>
  return (
    <span className="qx-bars">
      {DIMENSIONS.map((d) => {
        const v = dq[d.key]
        return (
          <span key={d.key} className="qx-bar" title={`${d.label}: ${v ?? 'nothing to judge by'}`}>
            <small>{d.short}</small>
            {v === null || v === undefined ? <span className="muted">—</span> : <Bar value={v} tone={qualityTone(v, floor)} />}
          </span>
        )
      })}
    </span>
  )
}

const DETAIL: { key: 'missing' | 'unconfirmed' | 'disagree' | 'conflicts'; text: string }[] = [
  { key: 'missing', text: 'Missing' },
  { key: 'unconfirmed', text: 'Not confirmed by a second source' },
  { key: 'disagree', text: 'Sources disagree' },
  { key: 'conflicts', text: 'Identity conflict' },
]

// The full card on a customer's page: each dimension with its score, how it is worked out, and what pulls it down.
export function QualityCard({ dq, labels, floor = 70 }: { dq: GoldenQuality; labels: Record<string, string>; floor?: number }) {
  const name = (f: string) => labels[f] ?? f
  return (
    <section className="card">
      <div className="hm-h">
        <h2>
          <Explain title="Data quality" text="Six dimensions, each 0 to 100, scored on every saved version of the golden record. A dimension with nothing to judge by (one source alone cannot agree or disagree) is left out of the overall score.">
            Data quality
          </Explain>
        </h2>
        <span className="muted text-sm">Overall {dq.overall ?? '—'}</span>
      </div>
      <div className="qx-grid">
        {DIMENSIONS.map((d) => {
          const v = dq[d.key]
          return (
            <div key={d.key} className={`qx-dim${v !== null && v < floor ? ' is-low' : ''}`}>
              <Explain title={d.label} text={d.how}>
                <span>{d.label}</span>
              </Explain>
              <span className="dq-filled">
                {v === null ? <span className="muted text-sm">Nothing to judge by</span> : <Bar value={v} tone={qualityTone(v, floor)} />}
                <b className="num">{v ?? '—'}</b>
              </span>
            </div>
          )
        })}
      </div>
      <ul className="qx-detail text-sm">
        {DETAIL.filter((x) => dq.detail?.[x.key]?.length).map((x) => (
          <li key={x.key}>
            <b>{x.text}:</b> {dq.detail[x.key].map(name).join(', ')}
          </li>
        ))}
        {dq.detail && dq.detail.rows.total > dq.detail.rows.clean && (
          <li>
            <b>Held back:</b> {dq.detail.rows.total - dq.detail.rows.clean} of {dq.detail.rows.total} source rows failed a column rule
          </li>
        )}
      </ul>
    </section>
  )
}
