import { useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../api/client'
import type { ColumnCounts, RegexLibrary, RulePreview } from '../api/types'
import { BrandMark } from './BrandMark'
import { Dialog } from './Dialog'
import { Examples } from './dq/Examples'
import { partsOf } from './dq/kit'
import { Icon } from './Icon'
import { n, Pill, Split } from './Lx'
import { LibrarySelect, OfferCard, type Offer, PreviewResult, RegexVerdict, RuleFit, useRegexCheck, useRuleFit } from './regex'
import { openGenie } from './GeniePanel'
import { useToast } from './Toasts'
import { ErrorAlert } from './ui'

export interface RuleColumn {
  name: string
  pattern: string
  needsLook: boolean
}

// Adding or changing a format rule in three steps: the column (or several columns sharing one regex), the rule,
// a preview on the table's rows.
// Nothing changes until "Apply rule".
export function RuleDialog({
  code,
  table,
  source,
  columns,
  column: fixed,
  start = '',
  library,
  counts,
  rows,
  onClose,
  onDone,
}: {
  code: string
  table: string
  source: string
  columns: RuleColumn[]
  column?: string
  start?: string
  library: RegexLibrary | null
  counts: ColumnCounts[]
  rows: number
  onClose: () => void
  onDone: () => void
}) {
  const toast = useToast()
  const [step, setStep] = useState(fixed ? 2 : 1)
  const first = fixed ?? columns.find((c) => c.needsLook && !c.pattern)?.name ?? columns[0]?.name ?? ''
  // The ticked columns, each with its own regex, set one after another in step 2 and saved together at the end.
  const [picked, setPicked] = useState<string[]>(first ? [first] : [])
  const [at, setAt] = useState(0) // which ticked column step 2 is on
  const [patterns, setPatterns] = useState<Record<string, string>>(() =>
    Object.fromEntries(columns.map((c) => [c.name, c.name === first && start ? start : c.pattern])),
  )
  const [skipped, setSkipped] = useState<string[]>([])
  const column = picked[at] ?? ''
  const many = picked.length > 1
  const current = columns.find((c) => c.name === column)
  const pattern = patterns[column] ?? ''
  const setPattern = (value: string) => setPatterns((old) => ({ ...old, [column]: value }))
  const check = useRegexCheck(pattern)
  const fit = useRuleFit(code, table, column, pattern, !!check?.valid)
  const [offers, setOffers] = useState<Offer[]>([])
  const [preview, setPreview] = useState<RulePreview | null>(null)
  const [previews, setPreviews] = useState<{ column: string; result: RulePreview }[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [seeing, setSeeing] = useState(false)
  const profile = counts.find((c) => c.name === column)
  const chosen = picked.filter((c) => !skipped.includes(c))

  const togglePick = (name: string) => {
    const next = picked.includes(name) ? picked.filter((p) => p !== name) : [...picked, name]
    setPicked(columns.map((c) => c.name).filter((c) => next.includes(c))) // keep the table's column order
  }
  const pickAll = (on: boolean) => setPicked(on ? columns.map((c) => c.name) : [])
  const goTo = (i: number) => {
    setAt(i)
    setOffers([])
    setSeeing(false)
    setError(null)
    setStep(2)
  }
  const startRules = () => {
    setSkipped([])
    goTo(0)
  }
  const fromLibrary = (chosen: string) => {
    const ready = library?.ready.find((r) => r.pattern === chosen)
    const saved = library?.saved.find((r) => r.pattern === chosen)
    const offer: Offer = {
      source: 'library',
      title: ready?.name ?? saved?.name ?? '',
      pattern: chosen,
      matching: ready ? [ready.example] : [],
      failing: ready ? [{ value: ready.bad[0], why: ready.bad[1] }] : [],
    }
    setOffers((old) => [...old.filter((o) => o.source !== 'library'), offer])
    setPattern(chosen)
  }
  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await work()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const showPreview = (skipping: string[] = skipped) =>
    run(async () => {
      if (many) {
        const todo = picked.filter((c) => !skipping.includes(c))
        const results = await Promise.all(todo.map((c) => api.rulePreview(code, table, c, patterns[c] ?? '')))
        setPreviews(todo.map((c, i) => ({ column: c, result: results[i] })))
      } else {
        setPreview(await api.rulePreview(code, table, column, pattern))
      }
      setStep(3)
    })
  // Step 2 forward: the next ticked column, or the preview after the last one.
  const next = (skip: boolean) => {
    const skipping = skip ? [...new Set([...skipped, column])] : skipped.filter((c) => c !== column)
    setSkipped(skipping)
    if (at < picked.length - 1) goTo(at + 1)
    else showPreview(skipping)
  }
  const apply = () =>
    run(async () => {
      if (many) {
        const done = await api.ruleApplyMany(code, table, chosen.map((c) => ({ column: c, pattern: patterns[c] ?? '' })))
        const clean = done.results.filter((r) => r.failed === 0).length
        toast('success', `Rules applied to ${n(done.results.length)} columns. ${n(clean)} have every row passing.`)
      } else {
        const done = await api.ruleApply(code, table, column, pattern)
        toast('success', `Rule applied to ${column}. ${n(done.passed)} of ${n(done.total)} rows pass.`)
      }
      onDone()
      onClose()
    })
  const remove = () =>
    run(async () => {
      await api.ruleRemove(code, table, column)
      toast('success', `Rule removed from ${column}.`)
      onDone()
      onClose()
    })

  const steps = ['Column', 'Rule', 'Preview']
  let body
  let footer
  if (step === 1) {
    body = (
      <>
      <div className="row rd-lead">
        <span className="muted text-sm sx-grow">Tick one column or several. Next, you set a rule for each one in turn.</span>
        <button type="button" className="link text-sm" onClick={() => pickAll(picked.length !== columns.length)}>
          {picked.length === columns.length ? 'Clear all' : 'Select all'}
        </button>
      </div>
      <div className="sx-checks">
        {columns.map((c) => (
          <label key={c.name}>
            <input type="checkbox" name="rule-column" checked={picked.includes(c.name)} onChange={() => togglePick(c.name)} />
            <span className="sx-grow">
              <b>{c.name}</b>
            </span>
            {c.pattern ? <Pill tone="plain">Has a rule</Pill> : c.needsLook ? <Pill tone="warn">Needs attention</Pill> : null}
          </label>
        ))}
      </div>
      </>
    )
    footer = (
      <>
        <button type="button" className="btn" onClick={onClose}>
          Cancel
        </button>
        <button type="button" className="btn btn-primary" disabled={!picked.length} onClick={startRules}>
          {many ? `Next (${n(picked.length)} columns)` : 'Next'}
        </button>
      </>
    )
  } else if (step === 2) {
    body = (
      <>
        {many && (
          <p className="row text-sm">
            <Pill tone="plain">
              Column {n(at + 1)} of {n(picked.length)}
            </Pill>
            <span className="muted">
              {n(picked.filter((c, i) => i < at && !skipped.includes(c)).length)} set
              {skipped.length ? ` · ${n(skipped.length)} skipped` : ''}
            </span>
          </p>
        )}
        <p className="rd-lead">
          Pick a rule for <b>{column}</b>. The whole value must match it.
        </p>
        <div className="dq-see">
          <button type="button" className="btn btn-sm" onClick={() => setSeeing(!seeing)}>
            <Icon name="search" size={14} /> {seeing ? 'Hide records' : 'See 10 records'}
          </button>
          <span className="muted text-sm">5 good and 5 wrong values to copy.</span>
        </div>
        {seeing && <Examples code={code} table={table} column={column} pattern={check?.valid ? pattern : ''} />}
        <div className="lx-ask">
          <LibrarySelect library={library} column={column} onPick={fromLibrary} />
          <button type="button" className="btn" onClick={openGenie}>
            <BrandMark size={16} /> Ask Lumina AI
          </button>
        </div>
        <p className="muted text-sm rd-lead">Need a new regex? Copy values from the records above, ask Lumina AI, then paste its regex below.</p>
        {offers.map((o) => (
          <OfferCard key={o.source} offer={o} chosen={o.pattern === pattern} onUse={() => setPattern(o.pattern)} />
        ))}
        <div className="lx-stack">
          <span className="lx-cap">The rule</span>
          <input
            className="input regex-input"
            aria-label={`Regular expression for ${column}`}
            placeholder="Use a suggestion, or type your own regex"
            spellCheck={false}
            value={pattern}
            onChange={(e) => setPattern(e.target.value)}
          />
          <RegexVerdict check={check} />
          <RuleFit result={fit} column={column} />
          <Link className="link text-sm" to="/studio/data/regex">
            Open the regex library
          </Link>
        </div>
        {error && <ErrorAlert message={error} />}
      </>
    )
    footer = (
      <>
        {!many && current?.pattern && (
          <button type="button" className="btn" style={{ marginRight: 'auto' }} disabled={busy} onClick={remove}>
            Remove rule
          </button>
        )}
        {fixed ? (
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
        ) : (
          <button type="button" className="btn" onClick={() => (at > 0 ? goTo(at - 1) : setStep(1))}>
            Back
          </button>
        )}
        {many && (
          <button type="button" className="btn" disabled={busy} onClick={() => next(true)}>
            Skip this column
          </button>
        )}
        <button type="button" className="btn btn-primary" disabled={busy || !check?.valid} onClick={() => (many ? next(false) : showPreview())}>
          {busy ? 'Checking…' : many && at < picked.length - 1 ? 'Next column' : 'Preview on every row'}
        </button>
      </>
    )
  } else {
    body = (
      <>
        {many ? (
          <div className="table-wrap">
            <table className="sx-table">
              <thead>
                <tr>
                  <th>Column</th>
                  <th>Rule</th>
                  <th className="num">Pass</th>
                  <th className="num">Fail</th>
                  <th className="num">Rows</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {picked.map((c, i) => {
                  const result = previews.find((p) => p.column === c)?.result
                  return (
                    <tr key={c}>
                      <td className="is-main">
                        <b>{c}</b>
                      </td>
                      <td>{result ? <code>{patterns[c]}</code> : <Pill tone="plain">Skipped, no rule</Pill>}</td>
                      <td className="num">{result ? n(result.passed) : '—'}</td>
                      <td className="num">{!result ? '—' : result.failed ? <Pill tone="warn">{n(result.failed)}</Pill> : '0'}</td>
                      <td className="num muted">{result ? n(result.total) : '—'}</td>
                      <td>
                        <button type="button" className="link text-sm" onClick={() => goTo(i)}>
                          Edit
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <>
            <code className="lx-code">{pattern}</code>
            {preview && <PreviewResult result={preview} column={column} />}
          </>
        )}
        <p className="muted text-sm rd-lead">Nothing changes until you apply. Held-back rows stay in the source untouched.</p>
        {error && <ErrorAlert message={error} />}
      </>
    )
    footer = (
      <>
        <button type="button" className="btn" onClick={() => goTo(many ? picked.length - 1 : at)}>
          Back
        </button>
        <button type="button" className="btn btn-primary" disabled={busy || !chosen.length} onClick={apply}>
          {many ? `Apply rules to ${n(chosen.length)} columns` : 'Apply rule'}
        </button>
      </>
    )
  }

  return (
    <Dialog title={!many && current?.pattern ? 'Change a format rule' : 'Add a format rule'} subtitle={`${table} · ${source}`} onClose={onClose} footer={footer}>
      {step > 1 && <ColumnStrip table={table} column={column} profile={profile} rows={rows} />}
      <ol className="rd-steps" aria-label="Steps">
        {steps.map((s, i) => (
          <li key={s} className={i + 1 === step ? 'is-now' : i + 1 < step ? 'is-done' : undefined} aria-current={i + 1 === step ? 'step' : undefined}>
            <b>{i + 1 < step ? <Icon name="check" size={12} /> : i + 1}</b>
            {s}
          </li>
        ))}
      </ol>
      {body}
    </Dialog>
  )
}

// Which table and column the rule is for, with what is inside it, so it is clear the right one was picked.
function ColumnStrip({ table, column, profile, rows }: { table: string; column: string; profile?: ColumnCounts; rows: number }) {
  const parts = profile ? partsOf(profile) : []
  return (
    <div className="rd-strip">
      <span className="rd-place">
        <span className="muted">{table}</span>
        <Icon name="chevron-right" size={13} />
        <b>{column}</b>
      </span>
      {profile && (
        <>
          <span className="muted text-sm">
            {n(profile.filled)} of {n(rows)} filled{profile.empty ? ` · ${n(profile.empty)} empty` : ''}
            {parts.length ? ` · ${parts.slice(0, 3).map((p) => `${p.label} ${n(p.count)}`).join(' · ')}` : ''}
          </span>
          {parts.length > 0 && <Split parts={parts} />}
        </>
      )}
    </div>
  )
}
