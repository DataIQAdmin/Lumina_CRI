import { useState } from 'react'

import { api } from '../../api/client'
import type { PersonCorrection, PersonDetail } from '../../api/types'
import { useApi } from '../../api/useApi'
import { useAuth } from '../../auth/AuthContext'
import { formatRelative } from '../../format'
import { Dialog } from '../Dialog'
import { Pill } from '../Lx'
import { useToast } from '../Toasts'
import { ErrorAlert } from '../ui'

const STATUS: Record<PersonCorrection['status'], 'warn' | 'ok' | 'plain'> = { pending: 'warn', approved: 'ok', rejected: 'plain' }

// Fixes to a customer's golden record: someone proposes one with evidence; a different person approves or rejects
// it (maker-checker). An approved fix wins over every source until it is corrected again.
export function CorrectionsCard({ p, onChanged }: { p: PersonDetail; onChanged: () => void }) {
  const toast = useToast()
  const { user } = useAuth()
  const caps = user?.capabilities ?? []
  const canPropose = caps.includes('propose_corrections')
  const canApprove = caps.includes('approve_corrections')
  const list = useApi(() => api.personCorrections(p.person), [p.person])
  const [open, setOpen] = useState(false)
  const [rejecting, setRejecting] = useState<PersonCorrection | null>(null)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)

  const act = async (work: () => Promise<unknown>, done: string) => {
    setBusy(true)
    try {
      await work()
      toast('success', done)
      list.reload()
      onChanged()
      return true
    } catch (e) {
      toast('error', (e as Error).message)
      return false
    } finally {
      setBusy(false)
    }
  }

  const items = list.data ?? []
  return (
    <section className="card">
      <div className="hm-h">
        <h2>Corrections</h2>
        {canPropose && (
          <button type="button" className="btn btn-sm" onClick={() => setOpen(true)}>
            Propose a fix
          </button>
        )}
      </div>
      {list.error && <ErrorAlert message={list.error} />}
      {items.length === 0 && !list.error && <p className="muted text-sm hm-empty">No fixes proposed for this customer.</p>}
      {items.map((c) => (
        <div key={c.id} className="hm-row">
          <div className="hm-grow">
            <b>
              {p.golden.find((g) => g.field === c.field)?.label ?? c.field}: <code>{c.value}</code>
            </b>
            <span className="muted text-sm">
              Was {c.previous_value || 'empty'} · {c.evidence_ref} · proposed by {c.proposed_by} {formatRelative(c.proposed_at)}
              {c.decided_by && ` · ${c.status} by ${c.decided_by}`}
              {c.decision_note && ` (${c.decision_note})`}
            </span>
          </div>
          <Pill tone={STATUS[c.status]}>{c.status}</Pill>
          {canApprove && c.status === 'pending' && c.proposed_by !== user?.username && (
            <>
              <button type="button" className="btn btn-sm btn-primary" disabled={busy}
                onClick={() => act(() => api.approveCorrection(c.id), 'Correction approved.')}>
                Approve
              </button>
              <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setRejecting(c)}>
                Reject
              </button>
            </>
          )}
          {c.status === 'pending' && c.proposed_by === user?.username && <span className="muted text-sm">Waiting for someone else</span>}
        </div>
      ))}
      {open && <ProposeDialog p={p} busy={busy} onClose={() => setOpen(false)}
        onSend={async (body) => (await act(() => api.proposeCorrection(p.person, body), 'Fix proposed. Someone else must approve it.')) && setOpen(false)} />}
      {rejecting && (
        <Dialog size="sm" title="Reject this fix?" onClose={() => setRejecting(null)}
          footer={
            <>
              <button type="button" className="btn" onClick={() => setRejecting(null)}>Cancel</button>
              <button type="button" className="btn btn-primary" disabled={busy || note.trim().length < 5}
                onClick={async () => {
                  if (await act(() => api.rejectCorrection(rejecting.id, note.trim()), 'Correction rejected.')) {
                    setRejecting(null)
                    setNote('')
                  }
                }}>
                Reject
              </button>
            </>
          }>
          <label className="field">
            <span>Why (at least 5 characters)</span>
            <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} />
          </label>
        </Dialog>
      )}
    </section>
  )
}

function ProposeDialog({ p, busy, onClose, onSend }: {
  p: PersonDetail
  busy: boolean
  onClose: () => void
  onSend: (body: { field: string; value: string; evidence_ref: string; reason: string }) => void
}) {
  const fields = p.golden.filter((g) => g.field !== 'aadhaar')
  const [field, setField] = useState(fields[0]?.field ?? 'name')
  const [value, setValue] = useState('')
  const [evidence, setEvidence] = useState('')
  const [reason, setReason] = useState('')
  const ready = value.trim() && evidence.trim() && reason.trim()
  return (
    <Dialog size="sm" title="Propose a fix" subtitle="A different person must approve it before it counts." onClose={onClose}
      footer={
        <>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="button" className="btn btn-primary" disabled={busy || !ready}
            onClick={() => onSend({ field, value: value.trim(), evidence_ref: evidence.trim(), reason: reason.trim() })}>
            Propose
          </button>
        </>
      }>
      <label className="field">
        <span>Field</span>
        <select value={field} onChange={(e) => setField(e.target.value)}>
          {fields.map((g) => (
            <option key={g.field} value={g.field}>{g.label}</option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>Correct value</span>
        <input value={value} onChange={(e) => setValue(e.target.value)} />
      </label>
      <label className="field">
        <span>Evidence (e.g. KYC form #4471)</span>
        <input value={evidence} onChange={(e) => setEvidence(e.target.value)} />
      </label>
      <label className="field">
        <span>Reason</span>
        <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} />
      </label>
    </Dialog>
  )
}
