import { useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../api/client'
import type { ReviewItem } from '../api/types'
import { useApi } from '../api/useApi'
import { DIMENSIONS } from '../components/customers/Quality'
import { Head } from '../components/dq/kit'
import { Icon } from '../components/Icon'
import { Loader } from '../components/Loader'
import { n, Pill, Seg } from '../components/Lx'
import { EmptyState, ErrorAlert } from '../components/ui'

type Reason = '' | ReviewItem['reasons'][number]
const REASON: Record<ReviewItem['reasons'][number], { text: string; tone: 'bad' | 'warn' | 'plain' }> = {
  conflict: { text: 'Identity conflict', tone: 'bad' },
  quality: { text: 'Low data quality', tone: 'warn' },
  correction: { text: 'Fix waiting for approval', tone: 'plain' },
}
const label = (d: string) => DIMENSIONS.find((x) => x.key === d)?.label ?? d

// The steward's work queue: golden records a person must look at before they count. Open one to approve it,
// keep a record apart, or propose or approve a fix (never your own).
export function ReviewQueuePage() {
  const [reason, setReason] = useState<Reason>('')
  const data = useApi(() => api.reviewQueue(reason), [reason])
  const d = data.data

  if (data.error) return <ErrorAlert message={data.error} />
  if (!d) return <Loader kind="scan" label="Loading the review queue" />

  return (
    <>
      <Head
        title="Review queue"
        text={`Golden records waiting for a person: identity conflicts first, then the lowest data quality (below ${d.quality_min}), and fixes waiting for a second person.`}
      />
      <Seg<Reason>
        label="Show"
        value={reason}
        onChange={setReason}
        options={[
          { value: '', label: `All ${n(d.count)}` },
          { value: 'conflict', label: `Conflicts ${n(d.counts.conflict)}` },
          { value: 'quality', label: `Low quality ${n(d.counts.quality)}` },
          { value: 'correction', label: `Fixes ${n(d.counts.correction)}` },
        ]}
      />
      {d.results.length === 0 ? (
        <EmptyState icon="check" title="Nothing to review">
          Every golden record is approved or good enough.
        </EmptyState>
      ) : (
        <section className="card">
          {d.results.map((x) => (
            <Link key={x.person} to={`/customers/${encodeURIComponent(x.person)}`} className="hm-row">
              <div className="hm-grow">
                <b>
                  {x.name || 'No name'} <small className="muted">{x.person} · version {x.version}</small>
                </b>
                <span className="text-sm">
                  {x.reasons.map((r) => (
                    <Pill key={r} tone={REASON[r].tone}>
                      {REASON[r].text}
                    </Pill>
                  ))}{' '}
                  <span className="muted">
                    {[
                      x.conflicts.length ? `Differs: ${x.conflicts.join(', ')}` : '',
                      Object.keys(x.low).length ? `Low: ${Object.entries(x.low).map(([k, v]) => `${label(k)} ${v}`).join(', ')}` : '',
                      x.corrections.length ? `${x.corrections.length} fix${x.corrections.length === 1 ? '' : 'es'} by ${x.corrections.map((c) => c.proposed_by).join(', ')}` : '',
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </span>
                </span>
              </div>
              <span className="muted text-sm">Quality {x.quality ?? '—'}</span>
              <Icon name="chevron-right" size={16} />
            </Link>
          ))}
        </section>
      )}
    </>
  )
}
