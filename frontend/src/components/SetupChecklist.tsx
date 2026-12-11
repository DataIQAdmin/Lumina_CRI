import { Link } from 'react-router-dom'

import { api } from '../api/client'
import type { SourceSetup } from '../api/types'
import { useApi } from '../api/useApi'
import { Icon } from './Icon'
import { n } from './Lx'

type Step = { key: keyof SourceSetup; title: string; detail: string; to?: string; action?: string }

// Where one source stands in setting it up, step by step, with a button for the first step not done yet.
// reload: a value that changes when the steps may have changed (a table checked or removed).
export function SetupChecklist({ code, reload }: { code: string; reload?: unknown }) {
  const setup = useApi(() => api.sourceSetup(code), [code, reload])
  const s = setup.data
  if (setup.error || !s) return null

  const q = `?source=${encodeURIComponent(code)}`
  const steps: Step[] = [
    { key: 'connected', title: 'Connected', detail: s.connected.done ? 'Lumina can read it' : 'Switched off', to: `/connectors/${code}`, action: 'Connection settings' },
    { key: 'tables', title: 'Tables read', detail: s.tables.done ? `${n(s.tables.count)} read` : 'Tick the customer tables below and check them' },
    {
      key: 'mapped', title: 'Fields mapped',
      detail: s.mapped.done
        ? `${n(s.mapped.tables)} table${s.mapped.tables === 1 ? '' : 's'} with a customer ID${s.mapped.missing.length ? ` · not mapped: ${s.mapped.missing.join(', ')}` : ''}`
        : 'Say which column holds the customer ID, name, PAN and so on',
      to: `/studio/data/field-mapping${q}`, action: 'Map fields',
    },
    { key: 'rules', title: 'Rules applied', detail: s.rules.done ? `${n(s.rules.tables)} of ${n(s.rules.of)} tables have rules` : 'Tables with no rule give no clean rows', to: `/studio/data/rules${q}`, action: 'Apply rules' },
    { key: 'silver', title: 'Clean rows', detail: s.silver.done ? `${n(s.silver.rows)} rows pass the rules` : 'No row passes the rules yet', to: `/studio/data/silver${q}`, action: 'Review silver' },
    { key: 'matched', title: 'Matched', detail: s.matched.done ? `${n(s.matched.profiles)} customer records in ${n(s.matched.people)} customers` : 'Run matching to build customers', to: '/customers', action: 'Run matching' },
  ]
  const next = steps.find((step) => !s[step.key].done)
  const doneCount = steps.filter((step) => s[step.key].done).length

  return (
    <section className="setup-list" aria-label="Setup">
      <div className="setup-head">
        <b>Setup</b>
        <span className="muted text-sm">{doneCount === steps.length ? 'Ready: its customers are matched' : `${doneCount} of ${steps.length} steps done`}</span>
      </div>
      <ol>
        {steps.map((step) => {
          const done = s[step.key].done
          const isNext = step === next
          return (
            <li key={step.key} className={done ? 'is-done' : isNext ? 'is-next' : undefined}>
              <span className="setup-mark" aria-label={done ? 'Done' : 'Not done'}>
                {done ? <Icon name="check" size={13} /> : steps.indexOf(step) + 1}
              </span>
              <span className="setup-text">
                <b>{step.title}</b>
                <small>{step.detail}</small>
              </span>
              {isNext && step.to && (
                <Link className="btn btn-sm btn-primary" to={step.to}>
                  {step.action} <Icon name="chevron-right" size={13} />
                </Link>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
